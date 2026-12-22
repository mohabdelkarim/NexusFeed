from __future__ import annotations

import json
import logging
import tempfile
import unittest
import xml.etree.ElementTree as ET
from datetime import UTC, datetime, timedelta
from email.utils import format_datetime
from pathlib import Path
from unittest import mock

import requests

from nexusfeed import curator, digest, feeds, health, readme, scoring, site
from nexusfeed.config import ROOT, load_config
from nexusfeed.store import Store
from nexusfeed.text import canonical_url, clean, has_term, is_safe_url, isoformat, url_hash

CONFIG = load_config()
NOW = datetime(2026, 12, 22, 12, 0, tzinfo=UTC)


def article(title="OpenAI releases a new model", tier="S", hours=1.0, source="OpenAI", url=None, summary=""):
    url = url or "https://example.com/" + "-".join(title.lower().split())
    return feeds.Article(title, summary, url, source, tier, NOW - timedelta(hours=hours))


def reply(status=200, stories=None, headers=None):
    response = mock.Mock(status_code=status, headers=headers or {}, text="error body")
    response.json.return_value = {"choices": [{"message": {"content": json.dumps({"stories": stories or []})}}]}
    return response


def verdict(index, relevance=3, novelty=3.0, impact=3.0, note="A thing happened."):
    return {"id": index, "relevance": relevance, "novelty": novelty, "impact": impact, "note": note}


def setUpModule():
    logging.disable(logging.CRITICAL)  # expected warnings would drown the test report


def tearDownModule():
    logging.disable(logging.NOTSET)


class RobustnessTests(unittest.TestCase):
    def test_unwritable_characters_are_removed(self):
        self.assertEqual(clean("bad\ud800 \ufffe text"), "bad text")

    def test_impossible_port_is_not_a_link(self):
        self.assertFalse(is_safe_url("http://example.com:99999999/x"))

    def test_one_broken_feed_does_not_stop_the_run(self):
        with mock.patch.object(feeds, "download", return_value=b""):
            with mock.patch.object(feeds, "parse_feed", side_effect=ValueError("broken")):
                self.assertEqual(feeds.fetch_feed(CONFIG.feeds[0], CONFIG, NOW), [])

    def test_old_feed_excerpts_are_shortened(self):
        self.assertEqual(site.note({"summary": "Short fact. The post X appeared first on Y."}), "Short fact.")
        self.assertLessEqual(len(site.note({"summary": "word " * 100})), 160)


class TextTests(unittest.TestCase):
    def test_keywords_match_whole_words_only(self):
        self.assertFalse(has_term("The Fairphone 6 Plus is modular and repairable", "ai"))
        self.assertFalse(has_term("Video of rapid rainfall in Spain", "api"))
        self.assertFalse(has_term("Video of rapid rainfall in Spain", "ide"))
        self.assertTrue(has_term("New AI agents for developers", "agent"))

    def test_canonical_url_drops_tracking(self):
        self.assertEqual(canonical_url("HTTPS://Example.com/a/?utm_source=x&id=1#top"), "https://example.com/a?id=1")

    def test_only_public_http_links(self):
        for url in ("javascript:alert(1)", "file:///etc/passwd", "http://localhost/x", "http://10.0.0.1/x"):
            self.assertFalse(is_safe_url(url), url)
        self.assertTrue(is_safe_url("https://openai.com/index/x"))


class FeedTests(unittest.TestCase):
    def test_published_mistakes_are_now_red_flags(self):
        for title in (
            "The absolute best Black Friday deals we’ve found (so far)",
            "The Fairphone 6 Plus is modular, repairable, and $100 off right now... 20% off",
            "How to build an agent",
            "Google’s 2026 year in review",
        ):
            self.assertIsNotNone(feeds.red_flag(title, "", CONFIG), title)
        self.assertIsNone(feeds.red_flag("What researchers learned about agents", "", CONFIG))

    def test_parse_feed_filters_old_unsafe_and_off_topic(self):
        def item(title, link, hours):
            date = format_datetime(NOW - timedelta(hours=hours))
            return f"<item><title>{title}</title><link>{link}</link><pubDate>{date}</pubDate></item>"

        xml = (
            "<rss version='2.0'><channel>"
            + "".join(
                [
                    item("A new LLM runtime", "https://example.com/keep", 1),
                    item("An old LLM runtime", "https://example.com/old", 60),
                    item("LLM link", "javascript:alert(1)", 1),
                    item("A repairable phone", "https://example.com/phone", 1),
                ]
            )
            + "</channel></rss>"
        )
        feed = next(f for f in CONFIG.feeds if f.filter)
        result = feeds.parse_feed(xml.encode(), feed, CONFIG, NOW)
        self.assertEqual([a.url for a in result], ["https://example.com/keep"])

    def test_candidates_dedupe_and_take_turns_between_sources(self):
        noisy = [article(f"Alpha{i} beta{i} gamma{i}", source="Noisy", tier="C", hours=0.1) for i in range(30)]
        quiet = article("Quiet lab ships compiler", source="Quiet", hours=5)
        copy = article("Quiet lab ships compiler", source="Copy", tier="C", hours=1, url="https://other.com/x")
        chosen = feeds.pick_candidates([*noisy, copy, quiet], CONFIG, set(), [])
        self.assertIn(quiet, chosen)
        self.assertNotIn(copy, chosen)
        self.assertEqual(len(chosen), CONFIG.rules["max_candidates"])
        self.assertNotIn(quiet, feeds.pick_candidates([quiet], CONFIG, {quiet.url_hash}, []))


class ScoringTests(unittest.TestCase):
    def test_best_story_is_chosen_after_local_scores(self):
        stale, fresh = article("Alpha model", hours=20), article("Beta model", hours=1)
        payload = {"stories": [verdict(0, novelty=3, impact=3), verdict(1, novelty=2.5, impact=2.5)]}
        ranked = scoring.rank(scoring.parse_scores(payload, [stale, fresh], CONFIG, NOW), CONFIG)
        self.assertEqual(ranked[0].article, fresh)

    def test_off_topic_stories_never_rank(self):
        payload = {"stories": [verdict(0, relevance=0)]}
        self.assertEqual(scoring.rank(scoring.parse_scores(payload, [article()], CONFIG, NOW), CONFIG), [])

    def test_bad_model_values_are_bounded_or_skipped(self):
        payload = {"stories": [verdict(0, novelty=99, impact=-4), verdict(1, novelty=float("nan")), verdict(9), "x"]}
        result = scoring.parse_scores(payload, [article(), article("Other story here")], CONFIG, NOW)
        self.assertEqual([(s.novelty, s.impact) for s in result], [(3.0, 0.0)])

    def test_rate_limit_is_retried(self):
        responses = [reply(429, headers={"retry-after": "7"}), reply(stories=[verdict(0)])]
        sleeps = []
        with mock.patch.object(scoring.requests, "post", side_effect=responses):
            result = scoring.score([article()], CONFIG, NOW, "key", sleep=sleeps.append)
        self.assertEqual((len(result), sleeps), (1, [7.0]))

    def test_persistent_bad_request_raises_instead_of_passing_silently(self):
        with mock.patch.object(scoring.requests, "post", return_value=reply(400)):
            with self.assertRaises(scoring.ScoringError):
                scoring.score([article()], CONFIG, NOW, "key", sleep=lambda _: None)

    def test_network_errors_raise_after_retries(self):
        with mock.patch.object(scoring.requests, "post", side_effect=requests.ConnectionError) as post:
            with self.assertRaises(scoring.ScoringError):
                scoring.score([article()], CONFIG, NOW, "key", sleep=lambda _: None)
        self.assertEqual(post.call_count, scoring.ATTEMPTS)

    def test_bad_key_fails_at_once(self):
        with mock.patch.object(scoring.requests, "post", return_value=reply(401)) as post:
            with self.assertRaises(scoring.ScoringError):
                scoring.score([article()], CONFIG, NOW, "key", sleep=lambda _: None)
        self.assertEqual(post.call_count, 1)


class RunTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.store = Store(Path(temp.name))
        (self.store.root / "README.md").write_text(f"top\n{readme.START}\n{readme.END}\nbottom\n", encoding="utf-8")

    def run_curator(self, articles, stories, now=NOW):
        with mock.patch.object(feeds, "fetch_all", return_value=articles):
            with mock.patch.object(scoring.requests, "post", return_value=reply(stories=stories)):
                return curator.run(CONFIG, self.store, now, "key")

    def test_publishes_once_and_never_repeats(self):
        first = self.run_curator([article()], [verdict(0)])
        second = self.run_curator([article()], [verdict(0)], NOW + timedelta(hours=4))
        self.assertTrue(first["posted"])
        self.assertFalse(second["posted"])
        self.assertEqual(len(self.store.load("posted_now.json", [])), 1)
        text = (self.store.root / "README.md").read_text(encoding="utf-8")
        self.assertIn("OpenAI releases a new model", text)
        self.assertTrue(text.startswith("top\n") and text.endswith("bottom\n"))

    def test_off_topic_story_is_not_published(self):
        self.assertFalse(self.run_curator([article()], [verdict(0, relevance=1)])["posted"])

    def test_cooldown_holds_the_story_then_publishes_it(self):
        self.run_curator([article()], [verdict(0)])
        other = article("Google ships faster inference engine")
        held = self.run_curator([other], [verdict(0)], NOW + timedelta(hours=1))
        self.assertFalse(held["posted"])
        later = self.run_curator([], [], NOW + timedelta(hours=4))
        self.assertEqual(later["url"], other.url)

    def test_held_story_loses_freshness_and_expires(self):
        held = {
            "url_hash": "h",
            "published_at": isoformat(NOW),
            "score": {"novelty": 2.5, "impact": 2.5, "freshness": 2, "source": 2},
        }
        memory = {"hashes": []}
        self.assertIsNotNone(curator.rescore_held(held, CONFIG, NOW + timedelta(hours=4), memory))
        self.assertIsNone(curator.rescore_held(held, CONFIG, NOW + timedelta(hours=20), memory))
        self.assertIsNone(curator.rescore_held(held, CONFIG, NOW + timedelta(hours=25), memory))

    def test_scoring_failure_leaves_state_untouched(self):
        with mock.patch.object(feeds, "fetch_all", return_value=[article()]):
            with mock.patch.object(scoring, "score", side_effect=scoring.ScoringError("down")):
                with self.assertRaises(scoring.ScoringError):
                    curator.run(CONFIG, self.store, NOW, "key")
        self.assertFalse((self.store.root / "data").exists())

    def test_corrupt_history_is_not_overwritten(self):
        (self.store.root / "data").mkdir()
        (self.store.root / "data" / "posted_now.json").write_text("{broken", encoding="utf-8")
        with self.assertRaises(ValueError):
            self.run_curator([article()], [verdict(0)])

    def test_digest_takes_facts_from_the_feed_not_the_model(self):
        items = [article(f"Story{i} word{i} thing{i}") for i in range(4)]
        stories = [{**verdict(i), "url": "https://evil.example", "title": "Invented"} for i in range(4)]
        with mock.patch.object(feeds, "fetch_all", return_value=items):
            with mock.patch.object(scoring.requests, "post", return_value=reply(stories=stories)):
                self.assertTrue(digest.run(CONFIG, self.store, NOW, "key"))
        saved = self.store.load("latest_digest.json", {})["stories"]
        self.assertEqual({s["url"] for s in saved}, {a.url for a in items})
        self.assertNotIn("Invented", {s["title"] for s in saved})


class OutputTests(unittest.TestCase):
    hostile = {
        "title": '[x](http://evil.test) <img src=x onerror=alert(1)> "q"',
        "url": "https://example.com/a_(b)",
        "source": "S<script>",
        "note": "<b>bold</b>",
        "published_at": isoformat(NOW),
        "saved_at": isoformat(NOW),
        "score": {"novelty": 3, "impact": 3, "freshness": 2, "source": 2},
    }

    def test_readme_escapes_feed_text(self):
        text = readme.render([self.hostile], CONFIG)
        self.assertNotIn("<img", text)
        self.assertNotIn("[x](http://evil.test)", text)
        self.assertIn("a_%28b%29", text)

    def test_site_and_feeds_escape_and_parse(self):
        with tempfile.TemporaryDirectory() as temp:
            store = Store(Path(temp))
            store.save("posted_now.json", [self.hostile, {**self.hostile, "url": "javascript:alert(1)"}])
            out = Path(temp) / "out"
            self.assertEqual(site.build(CONFIG, store, out), 1)
            page = (out / "index.html").read_text(encoding="utf-8")
            self.assertNotIn("<img src=x", page)
            self.assertNotIn("<script>", page)
            self.assertNotIn("{{", page)
            self.assertEqual(len(ET.parse(out / "feed.xml").findall("./channel/item")), 1)
            self.assertEqual(len(json.loads((out / "feed.json").read_text(encoding="utf-8"))["items"]), 1)

    def test_published_data_is_clean(self):
        items = Store(ROOT).load("posted_now.json", [])
        self.assertTrue(items)
        self.assertEqual(site.publishable(items), items)
        self.assertEqual(len({url_hash(i["url"]) for i in items}), len(items))
        self.assertFalse([i["title"] for i in items if feeds.red_flag(i["title"], "", CONFIG)])

    def test_silence_is_measured(self):
        self.assertIsNone(health.silent_days([], NOW))
        self.assertAlmostEqual(health.silent_days([{"saved_at": isoformat(NOW - timedelta(days=6))}], NOW), 6)


if __name__ == "__main__":
    unittest.main()
