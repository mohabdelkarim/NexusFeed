from __future__ import annotations

import html
import logging
import re

from .config import Config
from .store import Store
from .text import clean, is_safe_url, parse_time, truncate

START, END = "<!-- POST_NOW_START -->", "<!-- POST_NOW_END -->"
LIMIT = 8


def escape_markdown(value: object) -> str:
    text = clean(html.unescape(str(value or "")))
    text = re.sub(r"([\\`*_\[\]|~])", r"\\\1", text)
    return text.replace("<", "&lt;").replace(">", "&gt;")


def markdown_url(url: str) -> str:
    for char, code in (("(", "%28"), (")", "%29"), (" ", "%20"), ("<", "%3C"), (">", "%3E")):
        url = url.replace(char, code)
    return url


def render(items: list[dict], config: Config) -> str:
    lines = [START, "## Latest", ""]
    shown = [item for item in items if is_safe_url(str(item.get("url", "")))][:LIMIT]
    for item in shown:
        published = parse_time(item.get("published_at"))
        meta = escape_markdown(item.get("source"))
        if published:
            meta += f", published {published.day} {published:%b %Y}"
        title = escape_markdown(truncate(html.unescape(str(item.get("title", ""))), 110)) or "Untitled"
        lines.append(f"- [{title}]({markdown_url(item['url'])})<br><sub>{meta}</sub>")
    if not shown:
        lines.append("Nothing has cleared the bar yet.")
    lines += ["", f"[All stories]({config.site_url}archive/)", END]
    return "\n".join(lines)


def update(items: list[dict], config: Config, store: Store) -> None:
    path = store.root / "README.md"
    if not path.exists():
        return
    readme = path.read_text(encoding="utf-8")
    if START not in readme or END not in readme:
        logging.warning("README markers not found; leaving README unchanged.")
        return
    head, _, rest = readme.partition(START)
    updated = head + render(items, config) + rest.partition(END)[2]
    if updated != readme:
        store.write(path, updated)
