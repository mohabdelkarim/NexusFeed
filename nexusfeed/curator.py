"""One curator run: fetch, score, and publish at most one story."""

from __future__ import annotations

import json
import logging
from datetime import UTC, datetime, timedelta

from . import feeds, readme, scoring, status
from .config import Config, configure_logging, groq_api_key, load_config
from .store import Store
from .text import isoformat, parse_time, title_key

ARCHIVE_LIMIT = 500
MEMORY_DAYS = 30
TITLE_MEMORY_HOURS = 72


def load_memory(store: Store, now: datetime) -> dict:
    """What has been published recently, so that it is not published twice."""
    memory = store.load("posted_articles.json", {})
    cutoff = now - timedelta(days=MEMORY_DAYS)

    def recent(key: str) -> list[dict]:
        return [r for r in memory.get(key, []) if (t := parse_time(r.get("posted_at"))) and t >= cutoff]

    hash_records = recent("hash_records")
    return {
        "hash_records": hash_records,
        "recent_titles": recent("recent_titles"),
        "hashes": sorted({r["hash"] for r in hash_records}),
    }


def to_item(story: scoring.Scored, now: datetime) -> dict:
    article = story.article
    return {
        "url_hash": article.url_hash,
        "title": article.title,
        "summary": article.summary,
        "note": story.note,
        "why": story.why,
        "url": article.url,
        "source": article.source,
        "tier": article.tier,
        "published_at": isoformat(article.published),
        "saved_at": isoformat(now),
        "judged": {"model": scoring.GROQ_MODEL, "policy": scoring.POLICY, "at": isoformat(now)},
        "score": {
            "relevance": story.relevance,
            "novelty": story.novelty,
            "impact": story.impact,
            "freshness": story.freshness,
            "source": story.source,
            "total": story.total,
        },
    }


def rescore_held(held: dict | None, config: Config, now: datetime, memory: dict) -> dict | None:
    """A held story ages: recompute freshness, which ranks it, and drop it once too old."""
    if not isinstance(held, dict) or "score" not in held or held.get("url_hash") in memory["hashes"]:
        return None
    published = parse_time(held.get("published_at"))
    if not published or now - published > timedelta(hours=config.rules["max_hold_hours"]):
        return None
    score = dict(held["score"])
    try:
        score["freshness"] = scoring.freshness(published, now)
        score["total"] = round(sum(float(score[k]) for k in ("novelty", "impact", "freshness", "source")), 2)
    except (KeyError, TypeError, ValueError):
        return None
    return {**held, "score": score}


def may_publish(state: dict, config: Config, now: datetime) -> bool:
    if state["posts_today"] >= config.rules["max_posts_per_day"]:
        return False
    last = parse_time(state.get("last_post_time"))
    return not last or now - last >= timedelta(hours=config.rules["min_hours_between_posts"])


def run(config: Config, store: Store, now: datetime, api_key: str) -> dict:
    memory = load_memory(store, now)
    state = store.load("daily_state.json", {})
    today = now.date().isoformat()
    state = {
        "date": today,
        "posts_today": int(state.get("posts_today", 0)) if state.get("date") == today else 0,
        "last_post_time": state.get("last_post_time"),
        "pending_best": rescore_held(state.get("pending_best"), config, now, memory),
    }
    archive = store.load("posted_now.json", [])

    title_cutoff = now - timedelta(hours=TITLE_MEMORY_HOURS)
    seen_titles = [r["cleaned_title"] for r in memory["recent_titles"] if parse_time(r["posted_at"]) >= title_cutoff]
    articles, feed_states = feeds.fetch_all(config, now)
    if feed_states and "ok" not in feed_states.values():
        raise feeds.FeedError("No feed returned anything from the last week.")
    candidates = feeds.pick_candidates(
        articles,
        config,
        set(memory["hashes"]) | {i.get("url_hash") for i in archive},
        seen_titles,
    )
    logging.info("%s candidate(s) to score.", len(candidates))

    scored = scoring.score(candidates, config, now, api_key) if candidates else []
    ranked = scoring.rank(scored, config)
    for story in ranked[:5]:
        logging.info("value %.2f, rank %.2f: %s", story.value, story.total, story.article.title)
    best = next((to_item(story, now) for story in ranked if scoring.clears(story, config)), None)

    held = state["pending_best"]
    if held and (not best or held["score"]["total"] > best["score"]["total"]):
        best, held = held, best

    published = None
    if best and may_publish(state, config, now):
        published = {**best, "saved_at": isoformat(now)}
        archive = [published, *[i for i in archive if i.get("url_hash") != published["url_hash"]]][:ARCHIVE_LIMIT]
        memory["hash_records"].append({"hash": published["url_hash"], "posted_at": published["saved_at"]})
        memory["recent_titles"].append(
            {"cleaned_title": title_key(published["title"]), "posted_at": published["saved_at"]}
        )
        memory["hashes"] = sorted({r["hash"] for r in memory["hash_records"]})
        state["posts_today"] += 1
        state["last_post_time"] = published["saved_at"]
        state["pending_best"] = held
        logging.info("Published: %s (%.2f)", published["title"], published["score"]["total"])
    else:
        state["pending_best"] = best
        logging.info("Nothing published%s.", "; holding the best story" if best else "")

    if published:
        outcome = "published"
    elif len(scored) < len(candidates):
        outcome = "partial"
    else:
        outcome = "held" if best else "nothing_selected"
    status.record_run(
        store, now, len(archive), feed_states, outcome=outcome, candidates=len(candidates), scored=len(scored)
    )
    store.save("posted_now.json", archive)
    store.save("posted_articles.json", memory)
    store.save("daily_state.json", state)
    readme.update(archive, config, store)
    return {
        "posted": bool(published),
        "title": published["title"] if published else "",
        "url": published["url"] if published else "",
        "score": scoring.value(published["score"]) if published else 0.0,
    }


def main() -> int:
    configure_logging()
    store = Store()
    result_path = store.root / "run_result.json"
    result_path.unlink(missing_ok=True)
    try:
        result = run(load_config(), store, datetime.now(UTC), groq_api_key())
    except (feeds.FeedError, scoring.ScoringError) as exc:
        logging.error("Run failed: %s", exc)
        return 1
    store.write(result_path, json.dumps(result) + "\n")
    return 0
