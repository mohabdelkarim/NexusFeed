from __future__ import annotations

import logging
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from email.utils import parsedate_to_datetime

import feedparser
import requests

from .config import Config, Feed
from .text import canonical_url, clean, has_term, is_safe_url, same_story, strip_html, title_key, truncate, url_hash

HEADERS = {
    "User-Agent": "NexusFeedBot/1.0 (+https://github.com/mohabdelkarim/NexusFeed)",
    "Accept": "application/rss+xml, application/atom+xml, application/xml, text/xml;q=0.9, */*;q=0.8",
}
TIER_ORDER = {"S": 0, "A": 1, "B": 2, "C": 3}


@dataclass(frozen=True)
class Article:
    title: str
    summary: str
    url: str
    source: str
    tier: str
    published: datetime

    @property
    def url_hash(self) -> str:
        return url_hash(self.url)

    @property
    def title_key(self) -> str:
        return title_key(self.title)


def entry_time(entry) -> datetime | None:
    for key in ("published_parsed", "updated_parsed"):
        if value := getattr(entry, key, None):
            return datetime(*value[:6], tzinfo=UTC)
    for key in ("published", "updated"):
        try:
            return parsedate_to_datetime(getattr(entry, key, "")).astimezone(UTC)
        except (TypeError, ValueError, IndexError):
            continue
    return None


def download(url: str) -> bytes:
    response = requests.get(url, headers=HEADERS, timeout=20)
    response.raise_for_status()
    return response.content


def parse_feed(content: bytes, feed: Feed, config: Config, now: datetime) -> list[Article]:
    oldest = now - timedelta(hours=config.rules["max_article_age_hours"])
    articles = []
    for entry in feedparser.parse(content).entries:
        published = entry_time(entry)
        if not published or not oldest <= published <= now + timedelta(minutes=5):
            continue
        title = strip_html(getattr(entry, "title", ""))
        link = clean(getattr(entry, "link", ""))
        if not title or not is_safe_url(link):
            continue
        summary = truncate(strip_html(getattr(entry, "summary", "")), 300)
        if feed.filter and not any(has_term(f"{title} {summary}", word) for word in config.keywords):
            continue
        articles.append(Article(title, summary, canonical_url(link), feed.name, feed.tier, published))
    return sorted(articles, key=lambda a: a.published, reverse=True)[: feed.max_articles]


def fetch_feed(feed: Feed, config: Config, now: datetime) -> list[Article]:
    for url in feed.urls:
        try:
            return parse_feed(download(url), feed, config, now)
        except requests.RequestException as exc:
            logging.warning("Feed fetch failed for %s via %s: %s", feed.name, url, exc)
        except Exception:  # one malformed feed must not stop the run
            logging.exception("Could not read the feed for %s via %s", feed.name, url)
    return []


def fetch_all(config: Config, now: datetime) -> list[Article]:
    with ThreadPoolExecutor(max_workers=8) as pool:
        batches = list(pool.map(lambda feed: fetch_feed(feed, config, now), config.feeds))
    for feed, batch in zip(config.feeds, batches, strict=True):
        logging.info("Fetched %s article(s) from %s.", len(batch), feed.name)
    return [article for batch in batches for article in batch]


def red_flag(title: str, summary: str, config: Config) -> str | None:
    lowered = title.strip().lower()
    for phrase in config.title_start_red_flags:
        if lowered.startswith(phrase + " "):
            return phrase
    text = f"{title} {summary[:300]}"
    return next((phrase for phrase in config.red_flags if has_term(text, phrase)), None)


def pick_candidates(
    articles: list[Article], config: Config, seen_hashes: set[str], seen_titles: list[str]
) -> list[Article]:
    """Drop listicles and repeats, keep the best source per story, then take turns between sources."""
    unique: list[Article] = []
    for article in sorted(articles, key=lambda a: (TIER_ORDER[a.tier], -a.published.timestamp())):
        if flag := red_flag(article.title, article.summary, config):
            logging.info('Red flag "%s": %s', flag, article.title)
            continue
        if article.url_hash in seen_hashes or any(same_story(article.title_key, t) for t in seen_titles):
            continue
        if any(article.url_hash == u.url_hash or same_story(article.title_key, u.title_key) for u in unique):
            continue
        unique.append(article)

    by_source: dict[str, list[Article]] = {}
    for article in sorted(unique, key=lambda a: a.published, reverse=True):
        by_source.setdefault(article.source, []).append(article)
    chosen: list[Article] = []
    round_number = 0
    while len(chosen) < config.rules["max_candidates"]:
        layer = [items[round_number] for items in by_source.values() if len(items) > round_number]
        if not layer:
            break
        layer.sort(key=lambda a: a.published, reverse=True)
        chosen.extend(layer[: config.rules["max_candidates"] - len(chosen)])
        round_number += 1
    return chosen
