"""Measure the relevance gate against the hand-labelled headlines (needs GROQ_API_KEY)."""

import sys
from datetime import UTC, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from eval.labelled import CASES
from nexusfeed import scoring
from nexusfeed.config import groq_api_key, load_config
from nexusfeed.feeds import Article


def main() -> int:
    config, now = load_config(), datetime.now(UTC)
    articles = [Article(title, "", f"https://example.com/{i}", "Eval", "A", now) for i, (title, _) in enumerate(CASES)]
    results = {}
    for start in range(0, len(articles), 8):
        for s in scoring.score(articles[start : start + 8], config, now, groq_api_key()):
            results[s.article.title] = s.relevance >= config.rules["min_relevance"]
    wrong = [(title, expected) for title, expected in CASES if results.get(title) != expected]
    passed = [t for t, _ in CASES if results.get(t)]
    correct_pass = sum(1 for title, expected in CASES if expected and results.get(title))
    print(f"Agreement: {len(CASES) - len(wrong)}/{len(CASES)}")
    print(f"Precision of the gate: {correct_pass}/{len(passed)}")
    for title, expected in wrong:
        print(f"  expected {'on' if expected else 'off'} topic: {title}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
