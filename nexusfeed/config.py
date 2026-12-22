from __future__ import annotations

import json
import logging
import os
import time
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


@dataclass(frozen=True)
class Feed:
    name: str
    tier: str
    urls: tuple[str, ...]
    filter: bool = False  # apply the keyword filter (for general-interest feeds)
    max_articles: int = 3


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


def load_config(path: Path = ROOT / "config" / "topic.json") -> Config:
    raw = json.loads(path.read_text(encoding="utf-8"))
    feeds = tuple(Feed(**{**feed, "urls": tuple(feed["urls"])}) for feed in raw.pop("feeds"))
    for key in ("keywords", "red_flags", "title_start_red_flags"):
        raw[key] = tuple(raw[key])
    return Config(feeds=feeds, **raw)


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
