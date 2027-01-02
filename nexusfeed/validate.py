"""Checks between the data and the public site. A failure here keeps the previous version online."""

from __future__ import annotations

import json
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta
from pathlib import Path

from .text import is_safe_url, parse_time

PAGES = ("", "archive/", "about/", "status/")
FILES = (*(f"{page}index.html" for page in PAGES), "feed.xml", "feed.json", "sitemap.xml", "style.css", "site.js")


class Invalid(ValueError):
    pass


def data(items: list[dict], state: dict, now: datetime) -> None:
    """Refuse an archive that is damaged or has lost most of its stories since the last run."""
    seen = set()
    for item in items:
        url, saved = str(item.get("url", "")), parse_time(item.get("saved_at"))
        if not is_safe_url(url) or not item.get("title"):
            raise Invalid(f"A story has no title or no usable link: {url[:100]}")
        if not saved or saved > now + timedelta(hours=1):
            raise Invalid(f"A story has a missing or future date: {url}")
        if url in seen:
            raise Invalid(f"A story is listed twice: {url}")
        seen.add(url)
    if len(items) * 2 < state.get("stories", 0):
        raise Invalid(f"The archive has {len(items)} stories, but the last run saved {state['stories']}.")


def site(out: Path, items: list[dict]) -> None:
    """Refuse a build with a missing file, or whose page, RSS and JSON feed disagree. items is newest first."""
    for name in FILES:
        if not (out / name).is_file() or not (out / name).stat().st_size:
            raise Invalid(f"{name} was not built.")
    links = [node.text for node in ET.parse(out / "feed.xml").findall("./channel/item/link")]
    entries = [entry["url"] for entry in json.loads((out / "feed.json").read_text(encoding="utf-8"))["items"]]
    expected = [item["url"] for item in items[: len(links)]]
    if links != entries or links != expected or bool(links) != bool(items):
        raise Invalid("The RSS feed, the JSON feed and the archive list different stories.")
    rows = (out / "archive" / "index.html").read_text(encoding="utf-8").count('<li class="story"')
    if rows != len(items):
        raise Invalid(f"The archive page lists {rows} of {len(items)} stories.")
