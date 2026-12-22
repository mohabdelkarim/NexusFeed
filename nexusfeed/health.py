"""Fail when too many feeds are dead, or when nothing has been published for days."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

import feedparser
import requests

from .config import Feed, load_config
from .feeds import download, entry_time
from .store import Store
from .text import parse_time

MAX_DEAD_FEEDS = 3
MAX_SILENT_DAYS = 5


def feed_status(feed: Feed, now: datetime) -> str:
    status = "DEAD"
    for url in feed.urls:
        try:
            entries = feedparser.parse(download(url)).entries
        except requests.RequestException:
            continue
        times = [t for entry in entries if (t := entry_time(entry))]
        if not times:
            continue
        if now - max(times) <= timedelta(days=7):
            return "OK"
        status = "STALE"
    return status


def silent_days(archive: list[dict], now: datetime) -> float | None:
    times = [t for item in archive if (t := parse_time(item.get("saved_at")))]
    return (now - max(times)).total_seconds() / 86400 if times else None


def main() -> int:
    config, now = load_config(), datetime.now(UTC)
    with ThreadPoolExecutor(max_workers=8) as pool:
        statuses = list(pool.map(lambda feed: feed_status(feed, now), config.feeds))
    for feed, status in zip(config.feeds, statuses, strict=True):
        print(f"{status:5}  {feed.name}")
    failures = []
    if statuses.count("DEAD") > MAX_DEAD_FEEDS:
        failures.append(f"{statuses.count('DEAD')} feeds are dead.")
    days = silent_days(Store().load("posted_now.json", []), now)
    if days is not None and days > MAX_SILENT_DAYS:
        failures.append(f"Nothing has been published for {days:.0f} days.")
    for failure in failures:
        print(f"ERROR: {failure}")
    return 1 if failures else 0
