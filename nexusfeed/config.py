from __future__ import annotations

import json
import logging
import os
import time
from dataclasses import dataclass, field
from pathlib import Path

from .text import is_safe_url

ROOT = Path(__file__).resolve().parent.parent
RULES = (
    "min_value",
    "min_relevance",
    "max_posts_per_day",
    "min_hours_between_posts",
    "max_article_age_hours",
    "max_hold_hours",
    "max_candidates",
)


@dataclass(frozen=True)
class Feed:
    name: str
    tier: str
    urls: tuple[str, ...]
    filter: bool = False  # apply the keyword filter (for general-interest feeds)
    max_articles: int = 3
    via: str = ""  # who serves the feed, when that is not the publisher


@dataclass(frozen=True)
class Config:
    name: str
    tagline: str
    audience: str
    topic: str
    site_url: str
    repo_url: str
    rules: dict
    source_points: dict
    keywords: tuple[str, ...]
    red_flags: tuple[str, ...]
    title_start_red_flags: tuple[str, ...]
    feeds: tuple[Feed, ...]
    topics: dict[str, list[str]] = field(default_factory=dict)  # page title: words that put a story there


def load_config(path: Path = ROOT / "config" / "topic.json") -> Config:
    raw = json.loads(path.read_text(encoding="utf-8"))
    feeds = tuple(Feed(**{**feed, "urls": tuple(feed["urls"])}) for feed in raw.pop("feeds"))
    for key in ("keywords", "red_flags", "title_start_red_flags"):
        raw[key] = tuple(raw[key])
    config = Config(feeds=feeds, **raw)
    if found := mistakes(config):
        raise ValueError(f"{path.name}: " + "; ".join(found))
    return config


def mistakes(config: Config) -> list[str]:
    """Settings that are valid JSON but would break a run or quietly stop publication."""
    found = []
    names = [feed.name for feed in config.feeds]
    found += [f"feed {name} is listed twice" for name in sorted({n for n in names if names.count(n) > 1})]
    for feed in config.feeds:
        if feed.tier not in config.source_points:
            found.append(f"feed {feed.name} has an unknown tier {feed.tier}")
        found += [f"feed {feed.name} has a bad address {url}" for url in feed.urls if not is_safe_url(url)]
        if not feed.urls:
            found.append(f"feed {feed.name} has no address")
        if feed.max_articles < 1:
            found.append(f"feed {feed.name} needs max_articles of 1 or more")
    if not config.feeds:
        found.append("there are no feeds")
    for key in RULES:
        value = config.rules.get(key)
        if not isinstance(value, (int, float)) or isinstance(value, bool) or value < 0:
            found.append(f"rule {key} must be a number of 0 or more")
        elif value == 0 and key in ("max_candidates", "max_article_age_hours", "max_posts_per_day"):
            found.append(f"rule {key} must be above 0")
    if not found:
        # Novelty and impact give at most 3 points each.
        if config.rules["min_value"] > 6 + max(config.source_points.values()):
            found.append("no story can reach min_value")
        if config.rules["min_relevance"] > 3:
            found.append("no story can reach min_relevance")
    return found


def configure_logging() -> None:
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", datefmt="%Y-%m-%dT%H:%M:%SZ"
    )
    logging.Formatter.converter = time.gmtime


def groq_api_key(root: Path = ROOT) -> str:
    """Read GROQ_API_KEY from the environment, falling back to a local .env file."""
    value = os.environ.get("GROQ_API_KEY", "").strip()
    env_file = root / ".env"
    if not value and env_file.exists():
        for line in env_file.read_text(encoding="utf-8").splitlines():
            key, _, raw = line.partition("=")
            if key.strip() == "GROQ_API_KEY":
                value = raw.strip().strip("\"'")
    if not value:
        raise OSError("Missing required secret: GROQ_API_KEY")
    return value
