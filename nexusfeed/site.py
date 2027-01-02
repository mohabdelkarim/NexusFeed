"""Build the static site, RSS and JSON feed from the data files. Uses only the standard library."""

from __future__ import annotations

import html
import json
import re
import shutil
import sys
import xml.etree.ElementTree as ET
from datetime import UTC, datetime, timedelta
from email.utils import format_datetime
from itertools import groupby
from pathlib import Path

from . import validate
from .config import ROOT, Config, load_config
from .store import Store
from .text import clean, has_term, is_safe_url, parse_time, truncate

HOME_LIMIT, FEED_LIMIT = 10, 30
TOPIC_MINIMUM = 3  # fewer stories than this do not make a useful page
BRIEFING_HOURS = 30  # a briefing older than this is not news any more
PARTS = {"novelty": 3, "impact": 3, "source": 2}
ATOM = "http://www.w3.org/2005/Atom"
OUTCOMES = {
    "published": "Published a story",
    "nothing_selected": "No new story was good enough",
    "held": "Found a story, waiting for its turn",
    "partial": "Some stories could not be scored",
}
FEED_STATES = {"ok": "Working", "stale": "Nothing new for a week", "dead": "Not answering"}
ET.register_namespace("atom", ATOM)


def esc(value: object) -> str:
    return html.escape(clean(html.unescape(str(value or ""))), quote=True)


def day(value: datetime) -> str:
    return f"{value.day} {value:%b %Y}"


def publishable(items: list[dict]) -> list[dict]:
    return [i for i in items if is_safe_url(str(i.get("url", ""))) and parse_time(i.get("saved_at"))]


def score_parts(item: dict) -> dict[str, float]:
    """The points that decided publication. Age only ranks stories, so it is left out."""
    score = item.get("score") or {}
    return {part: float(score.get(part, score.get(f"{part}_score", 0)) or 0) for part in PARTS}


def note(item: dict) -> str:
    """The model's one-line note, or a short excerpt of the feed summary for older stories."""
    if item.get("note"):
        return clean(item["note"])
    text = clean(html.unescape(str(item.get("summary") or "")))
    text = re.split(r"The post .{0,200}appeared first on|\[(?:…|\.\.\.)\]", text)[0].strip()
    return truncate(text, 160)


def fill(name: str, values: dict[str, str]) -> str:
    """Fill a template in one pass, so a story title can never act as a placeholder."""
    template = (ROOT / "web" / name).read_text(encoding="utf-8")
    return re.sub(r"\{\{(\w+)\}\}", lambda match: values[match[1]], template)


def story(item: dict, notes: bool = True) -> str:
    saved, published = parse_time(item.get("saved_at")), parse_time(item.get("published_at"))
    meta = f"<span>{esc(item.get('source'))}</span>"
    if published and (not saved or published.date() != saved.date()):
        meta += f' <span>published <time datetime="{published:%Y-%m-%d}">{day(published)}</time></span>'
    if item.get("score") and saved:
        parts = score_parts(item)
        detail = "".join(f"<li>{part.title()}: {points:g} of {PARTS[part]}</li>" for part, points in parts.items())
        total = f"{sum(parts.values()):g} of {sum(PARTS.values())}"
        meta += f" <details><summary>Score {total}</summary><ul>{detail}</ul></details>"
    text = f"<p>{esc(note(item))}</p>" if notes and note(item) else ""
    if notes and item.get("why"):
        text += f'<p class="why">Why it matters: {esc(item["why"])}</p>'
    return (
        f'<li class="story"><a href="{esc(item["url"])}" rel="noopener">{esc(item.get("title"))}</a>'
        f'{text}<div class="meta">{meta}</div></li>'
    )


def section(heading: str, rows: list[str], name: str = "") -> str:
    css = f' class="{name}"' if name else ""
    return f"<section{css}>{heading}<ul>{''.join(rows)}</ul></section>"


def days(items: list[dict], archive: str, notes: bool) -> list[str]:
    """One section per day. Headings on the home page link to the same day in the archive."""
    sections = []
    for date, group in groupby(items, key=lambda i: parse_time(i["saved_at"]).date()):
        anchor = "" if archive else f' id="{date}"'
        heading = f'<h2{anchor}><a href="{archive}#{date}"><time datetime="{date}">{day(date)}</time></a></h2>'
        sections.append(section(heading, [story(i, notes) for i in group]))
    return sections


def briefing(digest: dict, listed: set[str], now: datetime) -> str:
    """Today's other stories. Anything already listed above is left out, and so is an old briefing."""
    saved = parse_time(digest.get("saved_at"))
    if not saved or now - saved > timedelta(hours=BRIEFING_HOURS):
        return ""
    rows = [
        story({**s, "score": None})
        for s in digest.get("stories", [])
        if is_safe_url(str(s.get("url", ""))) and s["url"] not in listed
    ]
    heading = f'<h2>Also worth reading, <time datetime="{saved:%Y-%m-%d}">{day(saved)}</time></h2>'
    return section(heading, rows) if rows else ""


def checked(state: dict) -> str:
    """When the last run finished. site.js adds a warning if that was long ago."""
    time = parse_time(state.get("checked_at"))
    if not time:
        return "No check has been recorded yet."
    feeds = state.get("feeds") or {}
    working = sum(1 for value in feeds.values() if value != "dead")
    return (
        f'Last checked <time datetime="{state["checked_at"]}" data-checked>{day(time)}, {time:%H:%M} UTC</time>. '
        f"{working} of {len(feeds)} sources answered."
    )


def home(items: list[dict], digest: dict, state: dict, now: datetime) -> str:
    shown = items[:HOME_LIMIT]
    sections = days(shown, "archive/", notes=True)
    if sections:
        sections[0] = sections[0].replace("<section>", '<section class="lead">', 1)
    sections.insert(1, briefing(digest, {i["url"] for i in shown}, now))
    status = f'<p class="status">{checked(state)} <a href="status/">Status</a></p>' if state.get("checked_at") else ""
    more = f'<p><a href="archive/">All stories ({len(items)})</a></p>' if items else "<p>No stories yet.</p>"
    return status + "".join(sections) + more


def topics(items: list[dict], config: Config) -> dict[str, tuple[str, list[dict]]]:
    """Topic pages with enough stories, as path: (name, stories). A story can have several topics."""
    pages = {}
    for name, words in config.topics.items():
        found = [i for i in items if any(has_term(f"{i.get('title')} {note(i)}", word) for word in words)]
        if len(found) >= TOPIC_MINIMUM:
            pages[f"topics/{re.sub('[^a-z0-9]+', '-', name.lower()).strip('-')}/"] = (name, found)
    return pages


def archive(items: list[dict], topic_pages: dict[str, tuple[str, list[dict]]]) -> str:
    links = " ".join(f'<a href="../{path}">{esc(name)}</a>' for path, (name, _) in topic_pages.items())
    return (
        "<h1>Archive</h1>"
        + (f'<nav class="topics" aria-label="Topics">{links}</nav>' if links else "")
        + '<form id="search" role="search" hidden><label for="q">Search titles and sources</label>'
        '<input id="q" name="q" type="search" autocomplete="off"><p id="count" role="status"></p></form>'
        + ("".join(days(items, "", notes=False)) or "<p>No stories yet.</p>")
    )


def about(config: Config) -> str:
    rules = config.rules
    return fill(
        "about.html",
        {
            "feeds": str(len(config.feeds)),
            "bar": f"{rules['min_value']:g}",
            "relevance": str(rules["min_relevance"]),
            "hours": str(rules["max_article_age_hours"]),
            "daily": str(rules["max_posts_per_day"]),
            "gap": str(rules["min_hours_between_posts"]),
            "repo": esc(config.repo_url),
        },
    )


def status_page(config: Config, state: dict) -> str:
    def table(caption: str, head: tuple[str, ...], rows: list[tuple[str, ...]]) -> str:
        cells = "".join(f'<th scope="col">{h}</th>' for h in head)
        body = "".join("<tr>" + "".join(f"<td>{c}</td>" for c in row) + "</tr>" for row in rows)
        return f"<table><caption>{caption}</caption><thead><tr>{cells}</tr></thead><tbody>{body}</tbody></table>"

    runs = [
        (
            f"{day(at)}, {at:%H:%M}",
            OUTCOMES.get(run.get("outcome"), esc(run.get("outcome"))),
            f"{int(run.get('scored', 0))} of {int(run.get('candidates', 0))}",
        )
        for run in state.get("runs", [])
        if (at := parse_time(run.get("at")))
    ]
    states = state.get("feeds") or {}
    sources = [
        (
            esc(feed.name) + (f"<br><small>Read through {esc(feed.via)}</small>" if feed.via else ""),
            f"{config.source_points[feed.tier]:g}",
            FEED_STATES.get(states.get(feed.name), "Not checked yet"),
        )
        for feed in config.feeds
    ]
    return (
        f"<h1>Status</h1><p>{checked(state)}</p>"
        + (table("Recent checks", ("Time (UTC)", "Result", "Stories scored"), runs) if runs else "")
        + table("Sources", ("Source", "Points", "State at the last check"), sources)
    )


def page(config: Config, path: str, title: str, description: str, main: str) -> str:
    url = config.site_url + path
    data = {
        "@context": "https://schema.org",
        "@type": "CollectionPage" if path in ("", "archive/") else "WebPage",
        "name": title,
        "description": description,
        "url": url,
        "isPartOf": {"@type": "WebSite", "name": config.name, "url": config.site_url},
    }
    return fill(
        "layout.html",
        {
            "title": esc(title),
            "description": esc(description),
            "name": esc(config.name),
            "tagline": esc(config.tagline),
            "site": esc(config.site_url),
            "url": esc(url),
            "repo": esc(config.repo_url),
            "root": "../" * path.count("/") or "./",
            "brand": "p" if path else "h1",  # the other pages have their own h1
            "data": json.dumps(data).replace("<", "\\u003c"),
            "main": main,
        },
    )


def rss(items: list[dict], config: Config) -> bytes:
    """pubDate is when the story was selected, so that feed readers show it as new."""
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
        published = parse_time(item.get("published_at"))
        origin = str(item.get("source", "")) + (f", published {day(published)}" if published else "")
        ET.SubElement(entry, "description").text = html.escape(clean(f"{note(item)} ({origin})"))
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
                    "_nexusfeed": {
                        "source_published_at": i.get("published_at"),
                        "selected_at": i["saved_at"],
                        "score": score_parts(i),
                    },
                }
                for i in items[:FEED_LIMIT]
            ],
        },
        indent=2,
    )


def sitemap(config: Config, paths: list[str]) -> str:
    urls = "".join(f"<url><loc>{esc(config.site_url + path)}</loc></url>" for path in paths)
    namespace = "http://www.sitemaps.org/schemas/sitemap/0.9"
    return f'<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="{namespace}">{urls}</urlset>\n'


def build(config: Config, store: Store, out: Path, now: datetime) -> int:
    items = publishable(store.load("posted_now.json", []))
    items.sort(key=lambda i: i["saved_at"], reverse=True)
    state, digest = store.load("status.json", {}), store.load("latest_digest.json", {})
    shutil.rmtree(out, ignore_errors=True)  # a file left from an older build must not pass the checks
    out.mkdir(parents=True, exist_ok=True)  # Windows keeps the folder itself while it is being served
    picked = f"{config.tagline}, picked from {len(config.feeds)} sources."
    topic_pages = topics(items, config)
    pages = {
        "": (f"{config.name}: {config.tagline}", picked, home(items, digest, state, now)),
        "archive/": (f"Archive, {config.name}", f"Every story {config.name} has picked.", archive(items, topic_pages)),
        "about/": (f"How it works, {config.name}", f"How {config.name} chooses its stories.", about(config)),
        "status/": (
            f"Status, {config.name}",
            "When the sources were last checked, and the result.",
            status_page(config, state),
        ),
    }
    for path, (name, found) in topic_pages.items():
        main = f'<h1>{esc(name)}</h1><p><a href="../../archive/">All stories</a></p>' + "".join(days(found, "", True))
        pages[path] = (f"{name}, {config.name}", f"{name}: stories picked by {config.name}.", main)
    for path, (title, description, main) in pages.items():
        store.write(out / path / "index.html", page(config, path, title, description, main))
    (out / "feed.xml").write_bytes(rss(items, config))
    store.write(out / "feed.json", json_feed(items, config))
    store.write(out / "sitemap.xml", sitemap(config, list(pages)))
    for asset in (ROOT / "web").iterdir():
        if asset.suffix != ".html":
            shutil.copy(asset, out / asset.name)
    return len(items)


def main() -> int:
    config, store, now, out = load_config(), Store(), datetime.now(UTC), ROOT / "_site"
    try:
        items = store.load("posted_now.json", [])
        validate.data(items, store.load("status.json", {}), now)
        count = build(config, store, out, now)
        validate.site(out, sorted(items, key=lambda i: i["saved_at"], reverse=True))
    except validate.Invalid as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    print(f"Built site with {count} stories.")
    return 0
