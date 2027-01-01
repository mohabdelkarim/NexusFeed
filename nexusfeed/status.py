"""What the last runs did, so that a quiet day and a broken pipeline never look the same."""

from __future__ import annotations

from datetime import datetime

from .store import Store
from .text import isoformat

FILE = "status.json"
RUN_LIMIT = 30


def record_run(store: Store, now: datetime, stories: int, feeds: dict[str, str], **run) -> None:
    """Save one finished curator run. A run that fails writes nothing, so checked_at stops moving."""
    state = store.load(FILE, {})
    state.update(checked_at=isoformat(now), stories=stories, feeds=feeds)
    state["runs"] = [{"at": isoformat(now), **run}, *state.get("runs", [])][:RUN_LIMIT]
    store.save(FILE, state)


def record_digest(store: Store, now: datetime, outcome: str) -> None:
    store.save(FILE, {**store.load(FILE, {}), "digest": {"at": isoformat(now), "outcome": outcome}})
