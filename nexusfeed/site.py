"""Build the static site, RSS and JSON feed from the data files."""

from __future__ import annotations

import html
import json
import re
import shutil
import xml.etree.ElementTree as ET
from email.utils import format_datetime
from itertools import groupby
from pathlib import Path

from .config import ROOT, Config, load_config
from .store import Store
from .text import clean, is_safe_url, parse_time, truncate

PAGE_LIMIT, FEED_LIMIT = 100, 30
PARTS = ("novelty", "impact", "freshness", "source")
ATOM = "http://www.w3.org/2005/Atom"
ET.register_namespace("atom", ATOM)


def esc(value: object) -> str:
    return html.escape(clean(html.unescape(str(value or ""))), quote=True)


def publishable(items: list[dict]) -> list[dict]:
    return [i for i in items if is_safe_url(str(i.get("url", ""))) and parse_time(i.get("saved_at"))]


def score_parts(item: dict) -> dict[str, float]:
    score = item.get("score") or {}
    return {part: float(score.get(part, score.get(f"{part}_score", 0)) or 0) for part in PARTS}


def note(item: dict) -> str:
    """The model's one-line note, or a short excerpt of the feed summary for older stories."""
    if item.get("note"):
        return clean(item["note"])
    text = clean(html.unescape(str(item.get("summary") or "")))
    text = re.split(r"The post .{0,200}appeared first on|\[(?:…|\.\.\.)\]", text)[0].strip()
    return truncate(text, 160)


def meter(item: dict, config: Config) -> str:
    parts = score_parts(item)
    total = sum(parts.values())
    label = f"Score {total:g} of 10: " + ", ".join(f"{k} {v:g}" for k, v in parts.items())
    segments = "".join(f'<i class="{k}" style="width:{v * 10:g}%"></i>' for k, v in parts.items())
    gate = config.rules["clear_score"] * 10
    return (
        f'<span class="score"><span class="meter" role="img" aria-label="{label}" title="{label}">{segments}'
        f'<b style="left:{gate:g}%"></b></span><span class="total">{total:g}</span></span>'
    )


def story(item: dict, config: Config) -> str:
    text = note(item)
    return (
        f'<article><h3><a href="{esc(item["url"])}" rel="noopener">{esc(item.get("title"))}</a></h3>'
        + (f"<p>{esc(text)}</p>" if text else "")
        + f'<div class="meta"><span>{esc(item.get("source"))}</span>{meter(item, config)}</div></article>'
    )


def page(items: list[dict], digest: dict, config: Config) -> str:
    days = []
    for day, group in groupby(items[:PAGE_LIMIT], key=lambda i: parse_time(i["saved_at"]).date()):
        days.append(f"<section><h2>{day:%A %d %B %Y}</h2>{''.join(story(i, config) for i in group)}</section>")
    top = "".join(
        f'<li><a href="{esc(s["url"])}" rel="noopener">{esc(s.get("title"))}</a>'
        f"<p>{esc(s.get('note'))} <span>{esc(s.get('source'))}</span></p></li>"
        for s in digest.get("stories", [])
        if is_safe_url(str(s.get("url", "")))
    )
    top_block = (
        f'<aside aria-labelledby="top"><h2 id="top">Top five, {esc(digest.get("date"))}</h2><ol>{top}</ol></aside>'
        if top
        else ""
    )
    legend = "".join(f'<li><i class="{part}"></i>{part.capitalize()}</li>' for part in PARTS)
    template = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
    values = {
        "name": esc(config.name),
        "tagline": esc(config.tagline),
        "site": esc(config.site_url),
        "repo": esc(config.repo_url),
        "gate": f"{config.rules['clear_score']:g}",
        "feeds": str(len(config.feeds)),
        "legend": legend,
        "digest": top_block,
        "stories": "".join(days) or "<p>Nothing has cleared the bar yet. Check back tomorrow.</p>",
    }
    for key, value in values.items():
        template = template.replace("{{" + key + "}}", value)
    return template


def rss(items: list[dict], config: Config) -> bytes:
    root = ET.Element("rss", version="2.0")
    channel = ET.SubElement(root, "channel")
    for tag, value in (("title", config.name), ("link", config.site_url), ("description", config.tagline)):
        ET.SubElement(channel, tag).text = value
    ET.SubElement(channel, f"{{{ATOM}}}link", href=config.site_url + "feed.xml", rel="self", type="application/rss+xml")
    for item in items[:FEED_LIMIT]:
        entry = ET.SubElement(channel, "item")
        ET.SubElement(entry, "title").text = clean(html.unescape(str(item.get("title", ""))))
        ET.SubElement(entry, "link").text = item["url"]
        ET.SubElement(entry, "guid").text = item["url"]
        ET.SubElement(entry, "pubDate").text = format_datetime(parse_time(item["saved_at"]))
        ET.SubElement(entry, "description").text = html.escape(clean(f"{note(item)} ({item.get('source', '')})"))
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)


def json_feed(items: list[dict], config: Config) -> str:
    return json.dumps(
        {
            "version": "https://jsonfeed.org/version/1.1",
            "title": config.name,
            "home_page_url": config.site_url,
            "feed_url": config.site_url + "feed.json",
            "items": [
                {
                    "id": i["url"],
                    "url": i["url"],
                    "title": clean(html.unescape(str(i.get("title", "")))),
                    "content_text": clean(note(i)) or clean(str(i.get("title", ""))),
                    "date_published": i["saved_at"],
                    "tags": [i.get("source", "")],
                }
                for i in items[:FEED_LIMIT]
            ],
        },
        indent=2,
    )


def build(config: Config, store: Store, out: Path) -> int:
    items = publishable(store.load("posted_now.json", []))
    items.sort(key=lambda i: i["saved_at"], reverse=True)
    out.mkdir(parents=True, exist_ok=True)
    store.write(out / "index.html", page(items, store.load("latest_digest.json", {}), config))
    (out / "feed.xml").write_bytes(rss(items, config))
    store.write(out / "feed.json", json_feed(items, config))
    for asset in (ROOT / "web").iterdir():
        if asset.name != "index.html":
            shutil.copy(asset, out / asset.name)
    return len(items)


def main() -> int:
    count = build(load_config(), Store(), ROOT / "_site")
    print(f"Built site with {count} stories.")
    return 0
