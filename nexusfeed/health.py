"""Fail when the pipeline has stopped doing its work, even if every workflow is green."""

from __future__ import annotations

from datetime import UTC, datetime

from .config import configure_logging, load_config
from .feeds import fetch_all
from .store import Store
from .text import parse_time

MAX_DEAD_FEEDS = 3
MAX_SILENT_DAYS = 5
MAX_HOURS_WITHOUT_A_RUN = 24  # GitHub skips some scheduled runs; gaps of 16 hours are normal


def silent_days(archive: list[dict], now: datetime) -> float | None:
    times = [t for item in archive if (t := parse_time(item.get("saved_at")))]
    return (now - max(times)).total_seconds() / 86400 if times else None


def problems(feed_states: list[str], archive: list[dict], state: dict, now: datetime) -> list[str]:
    found = []
    dead, working = feed_states.count("dead"), feed_states.count("ok")
    if dead > MAX_DEAD_FEEDS:
        found.append(f"{dead} feeds are dead.")
    if working * 2 < len(feed_states):
        found.append(f"Only {working} of {len(feed_states)} feeds have entries from the last week.")
    if not archive and state.get("stories"):
        found.append(f"The archive is empty, but the last run saved {state['stories']} stories.")
    days = silent_days(archive, now)
    if days is not None and days > MAX_SILENT_DAYS:
        found.append(f"Nothing has been published for {days:.0f} days.")
    checked = parse_time(state.get("checked_at"))  # absent until the first run has finished
    if checked and (hours := (now - checked).total_seconds() / 3600) > MAX_HOURS_WITHOUT_A_RUN:
        found.append(f"No curator run has finished for {hours:.0f} hours.")
    return found


def main() -> int:
    configure_logging()
    config, store, now = load_config(), Store(), datetime.now(UTC)
    _, states = fetch_all(config, now)
    for name, state in states.items():
        print(f"{state:5}  {name}")
    found = problems(list(states.values()), store.load("posted_now.json", []), store.load("status.json", {}), now)
    for problem in found:
        print(f"ERROR: {problem}")
    return 1 if found else 0
