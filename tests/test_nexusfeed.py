from __future__ import annotations

import json
import logging
import re
import tempfile
import unittest
import xml.etree.ElementTree as ET
from datetime import UTC, datetime, timedelta
from email.utils import format_datetime
from pathlib import Path
from unittest import mock

import requests

from nexusfeed import curator, digest, feeds, health, readme, scoring, site, status, validate
from nexusfeed.config import ROOT, Feed, load_config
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


def rss_feed(*hours):
    """A minimal RSS document with one on-topic story per age in hours."""
    rows = "".join(
        f"<item><title>LLM runtime {h}</title><link>https://example.com/{h}</link>"
        f"<pubDate>{format_datetime(NOW - timedelta(hours=h))}</pubDate></item>"
        for h in hours
    )
    return f"<rss version='2.0'><channel><title>x</title>{rows}</channel></rss>".encode()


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
                self.assertEqual(feeds.fetch_feed(CONFIG.feeds[0], CONFIG, NOW), ([], "dead"))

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


class FallbackTests(unittest.TestCase):
    feed = Feed("Two", "S", ("https://a.example/rss", "https://b.example/rss"))

    def fetch(self, *bodies):
        with mock.patch.object(feeds, "download", side_effect=list(bodies)) as download:
            articles, state = feeds.fetch_feed(self.feed, CONFIG, NOW)
        return len(articles), state, download.call_count

    def test_empty_or_wrong_content_tries_the_next_address(self):
        self.assertEqual(self.fetch(rss_feed(), rss_feed(1)), (1, "ok", 2))
        self.assertEqual(self.fetch(b"<html>Moved</html>", rss_feed(1)), (1, "ok", 2))

    def test_old_feed_tries_the_next_address(self):
        self.assertEqual(self.fetch(rss_feed(24 * 30), rss_feed(1)), (1, "ok", 2))

    def test_quiet_feed_is_healthy(self):
        self.assertEqual(self.fetch(rss_feed(72)), (0, "ok", 1))

    def test_stale_and_dead_are_told_apart(self):
        self.assertEqual(self.fetch(rss_feed(24 * 30), b""), (0, "stale", 2))
        self.assertEqual(self.fetch(b"", requests.ConnectionError()), (0, "dead", 2))


class ConfigTests(unittest.TestCase):
    def load(self, **changes):
        raw = json.loads((ROOT / "config" / "topic.json").read_text(encoding="utf-8"))
        for key, value in changes.items():
            raw[key] = {**raw[key], **value} if isinstance(value, dict) else value
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "topic.json"
            path.write_text(json.dumps(raw), encoding="utf-8")
            return load_config(path)

    def test_mistakes_are_reported_together(self):
        feed = {"name": "X", "tier": "Z", "urls": ["ftp://x"]}
        with self.assertRaises(ValueError) as caught:
            self.load(feeds=[feed, feed], rules={"max_candidates": -1})
        for part in ("tier", "ftp://x", "twice", "max_candidates"):
            self.assertIn(part, str(caught.exception))

    def test_a_bar_that_no_story_can_reach_is_rejected(self):
        with self.assertRaises(ValueError):
            self.load(rules={"min_value": 8.5})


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

    def test_missing_stories_are_asked_for_again(self):
        items = [article(f"Story{i} word{i} thing{i}") for i in range(14)]
        first, second = reply(stories=[verdict(i) for i in range(7)]), reply(stories=[verdict(i) for i in range(7)])
        with mock.patch.object(scoring.requests, "post", side_effect=[first, second]) as post:
            result = scoring.score(items, CONFIG, NOW, "key", sleep=lambda _: None)
        self.assertEqual({s.article for s in result}, set(items))
        again = json.loads(post.call_args.kwargs["json"]["messages"][1]["content"])["stories"]
        self.assertEqual([s["title"] for s in again], [a.title for a in items[7:]])

    def test_too_large_a_request_is_split_not_dropped(self):
        items = [article(f"Story{i} word{i} thing{i}") for i in range(8)]

        def post(url, headers, json, timeout):
            count = len(__import__("json").loads(json["messages"][1]["content"])["stories"])
            return reply(413) if count > 4 else reply(stories=[verdict(i) for i in range(count)])

        with mock.patch.object(scoring.requests, "post", side_effect=post):
            self.assertEqual(len(scoring.score(items, CONFIG, NOW, "key", sleep=lambda _: None)), 8)

    def test_scoring_under_half_of_the_stories_is_a_failure(self):
        items = [article(f"Story{i} word{i} thing{i}") for i in range(8)]
        answers = [reply(stories=[verdict(0)])] + [reply(stories=[])] * 9
        with mock.patch.object(scoring.requests, "post", side_effect=answers):
            with self.assertRaises(scoring.ScoringError):
                scoring.score(items, CONFIG, NOW, "key", sleep=lambda _: None)

    def test_provider_error_text_is_not_logged(self):
        logging.disable(logging.NOTSET)
        self.addCleanup(logging.disable, logging.CRITICAL)
        with mock.patch.object(scoring.requests, "post", return_value=reply(400)), self.assertLogs() as logs:
            with self.assertRaises(scoring.ScoringError):
                scoring.score([article()], CONFIG, NOW, "key", sleep=lambda _: None)
        self.assertNotIn("error body", " ".join(logs.output))

    def test_age_ranks_stories_but_does_not_rule_them_out(self):
        for tier in "SABC":
            old = scoring.parse_scores({"stories": [verdict(0)]}, [article(tier=tier, hours=40)], CONFIG, NOW)[0]
            self.assertTrue(scoring.clears(old, CONFIG), tier)
        weak = scoring.parse_scores({"stories": [verdict(0, novelty=2, impact=2)]}, [article()], CONFIG, NOW)[0]
        self.assertFalse(scoring.clears(weak, CONFIG))

    def test_reason_with_invented_facts_is_dropped(self):
        source = article("vLLM 2 adds caching", summary="Serving is faster on AMD cards.")
        for text, kept in (
            ("Teams that serve models on AMD cards can expect faster replies.", True),
            ("Teams that use Kubernetes can expect faster replies.", False),
            ("Serving becomes 40% faster.", False),
            ("Developers should review how they serve models.", False),
            ("If you serve models with vLLM 2, caching is now built in.", True),
        ):
            payload = {"stories": [{**verdict(0), "why": text}]}
            result = scoring.parse_scores(payload, [source], CONFIG, NOW)[0].why
            self.assertEqual(result, text if kept else "", text)

    def test_rate_limit_is_retried(self):
        responses = [reply(429, headers={"retry-after": "7"}), reply(stories=[verdict(0)])]
        sleeps = []
        with mock.patch.object(scoring.requests, "post", side_effect=responses):
            result = scoring.score([article()], CONFIG, NOW, "key", sleep=sleeps.append)
        self.assertEqual((len(result), sleeps), (1, [7.0]))

    def test_daily_limit_fails_at_once(self):
        with mock.patch.object(
            scoring.requests, "post", return_value=reply(429, headers={"retry-after": "860"})
        ) as post:
            with self.assertRaisesRegex(scoring.ScoringError, "daily limit"):
                scoring.score([article()], CONFIG, NOW, "key", sleep=lambda _: None)
        self.assertEqual(post.call_count, 1)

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
        with mock.patch.object(feeds, "fetch_all", return_value=(articles, {"OpenAI": "ok"})):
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
        self.assertEqual(later["score"], 8.0)

    def test_held_story_loses_freshness_and_expires(self):
        held = {
            "url_hash": "h",
            "published_at": isoformat(NOW),
            "score": {"novelty": 2.5, "impact": 2.5, "freshness": 2, "source": 2},
        }
        memory = {"hashes": []}
        later = curator.rescore_held(held, CONFIG, NOW + timedelta(hours=20), memory)
        self.assertEqual(later["score"]["total"], 7.5)
        self.assertIsNone(curator.rescore_held(held, CONFIG, NOW + timedelta(hours=49), memory))
        self.assertIsNone(curator.rescore_held(held, CONFIG, NOW, {"hashes": ["h"]}))

    def test_every_run_records_what_it_did(self):
        self.run_curator([article()], [verdict(0)])
        self.assertEqual(self.store.load("status.json", {})["runs"][0]["outcome"], "published")
        self.run_curator([article("Dull note about llms")], [verdict(0, novelty=0, impact=0)], NOW + timedelta(hours=4))
        saved = self.store.load("status.json", {})
        self.assertEqual([r["outcome"] for r in saved["runs"]], ["nothing_selected", "published"])
        self.assertEqual(saved["checked_at"], isoformat(NOW + timedelta(hours=4)))
        self.assertEqual((saved["stories"], saved["feeds"]), (1, {"OpenAI": "ok"}))

    def test_no_working_feed_is_a_failure(self):
        with mock.patch.object(feeds, "fetch_all", return_value=([], {"OpenAI": "dead", "GitHub": "stale"})):
            with self.assertRaises(feeds.FeedError):
                curator.run(CONFIG, self.store, NOW, "key")
        self.assertFalse((self.store.root / "data").exists())

    def test_incomplete_scoring_is_recorded(self):
        items = [article(f"Story{i} word{i} thing{i}") for i in range(4)]
        scored = scoring.parse_scores({"stories": [verdict(i, impact=0) for i in range(3)]}, items, CONFIG, NOW)
        with mock.patch.object(feeds, "fetch_all", return_value=(items, {})):
            with mock.patch.object(scoring, "score", return_value=scored):
                curator.run(CONFIG, self.store, NOW, "key")
        run = self.store.load("status.json", {})["runs"][0]
        self.assertEqual((run["outcome"], run["candidates"], run["scored"]), ("partial", 4, 3))

    def test_published_story_records_how_it_was_judged(self):
        self.run_curator([article()], [verdict(0)])
        item = self.store.load("posted_now.json", [])[0]
        self.assertEqual(item["score"]["relevance"], 3)
        self.assertEqual(item["judged"], {"model": scoring.GROQ_MODEL, "policy": scoring.POLICY, "at": isoformat(NOW)})

    def test_scoring_failure_leaves_state_untouched(self):
        with mock.patch.object(feeds, "fetch_all", return_value=([article()], {})):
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
        with mock.patch.object(feeds, "fetch_all", return_value=(items, {})):
            with mock.patch.object(scoring.requests, "post", return_value=reply(stories=stories)):
                self.assertTrue(digest.run(CONFIG, self.store, NOW, "key"))
        self.assertEqual(self.store.load("status.json", {})["digest"]["outcome"], "published")
        saved = self.store.load("latest_digest.json", {})["stories"]
        self.assertEqual({s["url"] for s in saved}, {a.url for a in items})
        self.assertNotIn("Invented", {s["title"] for s in saved})

    def test_skipped_digest_is_recorded(self):
        with mock.patch.object(feeds, "fetch_all", return_value=([], {})):
            self.assertFalse(digest.run(CONFIG, self.store, NOW, "key"))
        self.assertEqual(self.store.load("status.json", {})["digest"]["outcome"], "too_few_stories")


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
            self.assertEqual(site.build(CONFIG, store, out, NOW), 1)
            page = (out / "index.html").read_text(encoding="utf-8")
            self.assertNotIn("<img src=x", page)
            self.assertNotIn("S<script>", page)
            self.assertNotIn("{{", page)
            self.assertEqual(len(ET.parse(out / "feed.xml").findall("./channel/item")), 1)
            self.assertEqual(len(json.loads((out / "feed.json").read_text(encoding="utf-8"))["items"]), 1)

    def test_published_data_is_clean(self):
        items = Store(ROOT).load("posted_now.json", [])  # empty in a new fork
        self.assertEqual(site.publishable(items), items)
        self.assertEqual(len({url_hash(i["url"]) for i in items}), len(items))
        self.assertFalse([i["title"] for i in items if feeds.red_flag(i["title"], "", CONFIG)])


class SiteTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.store, self.out = Store(Path(temp.name)), Path(temp.name) / "out"

    def item(self, number, published=NOW, saved=NOW, **extra):
        return {
            "url": f"https://example.com/{number}",
            "url_hash": url_hash(f"https://example.com/{number}"),
            "title": f"Story {number}",
            "note": "It happened.",
            "source": "OpenAI",
            "published_at": isoformat(published),
            "saved_at": isoformat(saved),
            "score": {"novelty": 3, "impact": 2.5, "freshness": 2, "source": 2},
            **extra,
        }

    def build(self, items, digest_saved=None, **files):
        self.store.save("posted_now.json", items)
        if digest_saved:
            story = {"title": "Briefing story", "url": "https://example.com/b", "source": "InfoQ", "note": "Note."}
            self.store.save("latest_digest.json", {"saved_at": isoformat(digest_saved), "stories": [story]})
        for name, value in files.items():
            self.store.save(f"{name}.json", value)
        site.build(CONFIG, self.store, self.out, NOW)
        return (self.out / "index.html").read_text(encoding="utf-8")

    def test_briefing_sits_above_older_picks(self):
        page = self.build([self.item(1), self.item(2, saved=NOW - timedelta(days=9))], digest_saved=NOW)
        self.assertLess(page.index("Story 1"), page.index("Briefing story"))
        self.assertLess(page.index("Briefing story"), page.index("Story 2"))

    def test_reason_is_shown_when_there_is_one(self):
        page = self.build([self.item(1, why="Builds get faster."), self.item(2)])
        self.assertEqual(page.count("Why it matters"), 1)
        self.assertIn("Builds get faster.", page)

    def test_topic_page_needs_enough_stories(self):
        self.build([self.item(n, title=f"New coding agent {n}") for n in range(site.TOPIC_MINIMUM)])
        page = (self.out / "topics" / "agents" / "index.html").read_text(encoding="utf-8")
        self.assertEqual(page.count('<li class="story"'), site.TOPIC_MINIMUM)
        self.assertIn('href="../../style.css"', page)
        self.assertIn('href="../topics/agents/"', (self.out / "archive" / "index.html").read_text(encoding="utf-8"))
        self.assertIn("topics/agents/</loc>", (self.out / "sitemap.xml").read_text(encoding="utf-8"))
        self.build([self.item(1, title="New coding agent")])
        self.assertFalse((self.out / "topics").exists())

    def test_old_briefing_is_not_shown(self):
        self.assertNotIn("Briefing story", self.build([self.item(1)], digest_saved=NOW - timedelta(hours=40)))

    def test_late_pick_shows_both_dates(self):
        page = self.build([self.item(1, published=NOW - timedelta(days=1))])
        self.assertIn('published <time datetime="2026-12-21">21 Dec 2026</time>', page)
        self.assertIn("22 Dec 2026", page)

    def test_empty_archive_builds(self):
        self.assertIn("No stories yet", self.build([]))
        validate.site(self.out, [])

    def test_title_that_looks_like_a_template_is_plain_text(self):
        self.assertIn("{{main}} tricks", self.build([self.item(1, title="{{main}} tricks")]))

    def test_every_page_is_linked_and_listed(self):
        self.build([self.item(1)])
        sitemap = (self.out / "sitemap.xml").read_text(encoding="utf-8")
        for name in ("", "archive/", "about/", "status/"):
            page = (self.out / name / "index.html").read_text(encoding="utf-8")
            self.assertIn(f'<link rel="canonical" href="{CONFIG.site_url}{name}">', page)
            self.assertIn(f"<loc>{CONFIG.site_url}{name}</loc>", sitemap)
            for target in re.findall(r'(?:href|src)="(?!https?:)([^"#]+)', page):
                path = (self.out / name / target).resolve()
                self.assertTrue((path / "index.html").exists() if path.is_dir() else path.exists(), target)

    def test_broken_output_is_refused(self):
        items = [self.item(1), self.item(2)]
        self.build(items)
        validate.site(self.out, items)
        (self.out / "feed.json").write_text('{"items": []}', encoding="utf-8")
        with self.assertRaises(validate.Invalid):
            validate.site(self.out, items)

    def test_damaged_data_is_refused(self):
        good = self.item(1)
        validate.data([good], {}, NOW)
        cases = {
            "duplicate": [good, good],
            "no date": [{**good, "saved_at": "soon"}],
            "future": [{**good, "saved_at": isoformat(NOW + timedelta(days=2))}],
            "bad link": [{**good, "url": "javascript:alert(1)"}],
        }
        for name, items in cases.items():
            with self.subTest(name), self.assertRaises(validate.Invalid):
                validate.data(items, {}, NOW)
        for items in ([], [good]):
            with self.assertRaises(validate.Invalid):
                validate.data(items, {"stories": 29}, NOW)


class HealthTests(unittest.TestCase):
    def problems(self, archive=(), feeds_=("ok",) * 16, **state):
        return health.problems(list(feeds_), list(archive), state, NOW)

    def test_new_fork_is_healthy(self):
        self.assertEqual(self.problems(), [])

    def test_lost_archive_is_a_problem(self):
        self.assertTrue(self.problems(stories=29, checked_at=isoformat(NOW)))

    def test_silence_is_a_problem(self):
        self.assertTrue(self.problems([{"saved_at": isoformat(NOW - timedelta(days=6))}]))
        self.assertEqual(self.problems([{"saved_at": isoformat(NOW - timedelta(days=1))}]), [])

    def test_missing_runs_are_a_problem(self):
        archive = [{"saved_at": isoformat(NOW - timedelta(days=2))}]
        self.assertTrue(self.problems(archive, stories=1, checked_at=isoformat(NOW - timedelta(hours=30))))
        self.assertEqual(self.problems(archive, stories=1, checked_at=isoformat(NOW - timedelta(hours=16))), [])

    def test_many_stale_feeds_are_a_problem(self):
        self.assertEqual(self.problems(feeds_=["ok"] * 13 + ["stale"] * 3), [])
        self.assertTrue(self.problems(feeds_=["ok"] * 7 + ["stale"] * 9))
        self.assertTrue(self.problems(feeds_=["ok"] * 12 + ["dead"] * 4))

    def test_run_history_is_limited(self):
        with tempfile.TemporaryDirectory() as temp:
            store = Store(Path(temp))
            for hour in range(status.RUN_LIMIT + 5):
                status.record_run(store, NOW + timedelta(hours=hour), 1, {}, outcome="published")
            self.assertEqual(len(store.load("status.json", {})["runs"]), status.RUN_LIMIT)


if __name__ == "__main__":
    unittest.main()
