"""Daily top five. Titles, links and sources come from the feeds, never from the model."""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta

from . import feeds, scoring, status
from .config import Config, configure_logging, groq_api_key, load_config
from .store import Store
from .text import isoformat, parse_time, same_story, title_key, url_hash

SIZE, MINIMUM = 5, 3


def run(config: Config, store: Store, now: datetime, api_key: str) -> bool:
    history = store.load("digest_history.json", {})
    cutoff = now - timedelta(days=7)
    titles = [e for e in history.get("recent_titles", []) if (t := parse_time(e.get("sent_at"))) and t >= cutoff]
    hashes = list(history.get("url_hashes", []))

    articles, _ = feeds.fetch_all(config, now)
    candidates = feeds.pick_candidates(articles, config, set(hashes), [e["cleaned_title"] for e in titles])
    scored = scoring.score(candidates, config, now, api_key) if candidates else []
    chosen: list[scoring.Scored] = []
    for story in scoring.rank(scored, config):
        if story.note and not any(same_story(story.article.title_key, c.article.title_key) for c in chosen):
            chosen.append(story)
        if len(chosen) == SIZE:
            break
    if len(chosen) < MINIMUM:
        logging.warning("Only %s suitable stories; skipping today's digest.", len(chosen))
        status.record_digest(store, now, "too_few_stories")
        return False

    stories = [
        {
            "rank": position,
            "title": s.article.title,
            "note": s.note,
            "why": s.why,
            "url": s.article.url,
            "source": s.article.source,
            "published_at": isoformat(s.article.published),
            "score": s.total,
        }
        for position, s in enumerate(chosen, 1)
    ]
    store.save("latest_digest.json", {"date": now.date().isoformat(), "saved_at": isoformat(now), "stories": stories})
    store.save(
        "digest_history.json",
        {
            "url_hashes": (hashes + [url_hash(s["url"]) for s in stories])[-500:],
            "recent_titles": titles
            + [{"cleaned_title": title_key(s["title"]), "sent_at": isoformat(now), "url": s["url"]} for s in stories],
        },
    )
    status.record_digest(store, now, "published")
    logging.info("Digest saved with %s stories.", len(stories))
    return True


def main() -> int:
    configure_logging()
    try:
        run(load_config(), Store(), datetime.now(UTC), groq_api_key())
    except scoring.ScoringError as exc:
        logging.error("Scoring failed: %s", exc)
        return 1
    return 0
