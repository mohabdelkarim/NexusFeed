# NexusFeed

**AI and software news for developers.** 16 sources are read several times a day, every story is scored, and only the few that matter most to developers are published.

[**Read the site**](https://mohabdelkarim.github.io/NexusFeed/) · [RSS](https://mohabdelkarim.github.io/NexusFeed/feed.xml) · [JSON feed](https://mohabdelkarim.github.io/NexusFeed/feed.json) · [Status](https://mohabdelkarim.github.io/NexusFeed/status/)

[![CI](https://github.com/mohabdelkarim/NexusFeed/actions/workflows/ci.yml/badge.svg)](https://github.com/mohabdelkarim/NexusFeed/actions/workflows/ci.yml)
[![Curator](https://github.com/mohabdelkarim/NexusFeed/actions/workflows/news_bot.yml/badge.svg)](https://github.com/mohabdelkarim/NexusFeed/actions/workflows/news_bot.yml)
![License: MIT](https://img.shields.io/badge/license-MIT-green)

<!-- POST_NOW_START -->
## Latest

- [Physical AI’s big year came with warning signs of a possible slowdown](https://arstechnica.com/ai/2027/01/physical-ais-big-year-came-with-flashing-warning-signs-for-robotmaxxing)<br><sub>Ars Technica, 01 Jan 2027</sub>
- [Cognition brings its AI coding agent Devin to iPhone and iPad](https://techcrunch.com/2026/12/22/cognition-brings-its-ai-coding-agent-devin-to-iphone-and-ipad)<br><sub>TechCrunch, 22 Dec 2026</sub>
- [Fine-Tuning NVIDIA Nemotron 3.5 Decision for Model Handoff in Agents](https://huggingface.co/blog/nvidia/nemotron-decide-handoff)<br><sub>Hugging Face, 17 Dec 2026</sub>
- [OpenAI adds live video chat to ChatGPT](https://techcrunch.com/2026/12/18/openai-adds-live-video-chat-to-chatgpt)<br><sub>TechCrunch, 18 Dec 2026</sub>
- [Adding segmentation and text-free pointing to vLLM for Molmo 3](https://huggingface.co/blog/allenai/molmo3-vllm)<br><sub>Hugging Face, 17 Dec 2026</sub>
- [Who’s responsible for what an AI agent does with your money? No one’s sure](https://www.theverge.com/report/1057810/ai-agents-liability-banking-shopping-law)<br><sub>The Verge, 17 Dec 2026</sub>
- [You can talk to Muse on Meta’s AI smart glasses now](https://www.theverge.com/ai-artificial-intelligence/1057612/meta-ray-ban-ai-glasses-muse)<br><sub>The Verge, 16 Dec 2026</sub>
- [Try your Google AI Ultra plan in eligible coding agents](https://blog.google/innovation-and-ai/technology/developers-tools/google-ai-ultra-eligible-coding-agents)<br><sub>Google AI, 09 Dec 2026</sub>

[All stories and why they cleared](https://mohabdelkarim.github.io/NexusFeed/)
<!-- POST_NOW_END -->

## Quick tour

Open the [JSON feed](https://mohabdelkarim.github.io/NexusFeed/feed.json) and compare the latest story with its original source. Subscribe to the RSS feed for future picks.

<details>
<summary>Preview NexusFeed</summary>

![NexusFeed interface](.github/tour.jpg)

</details>

For research papers to complement the news feed, read [AI Paper Scout](https://github.com/mohabdelkarim/ai-paper-scout).

## How a story gets published

```mermaid
flowchart LR
  A[16 feeds] --> B[Drop listicles and repeats]
  B --> C[Model: relevance, novelty, impact]
  C --> D[Code: source points, freshness]
  D --> E{On topic and 6.5+ of 8}
  E -->|yes| F[Site, RSS, README]
  E -->|no| G[Dropped]
```

| Part | Points | Decided by |
|---|---|---|
| Novelty | 0 to 3 | model |
| Impact | 0 to 3 | model |
| Source | 0.5 to 2 | code, from the source tier |
| Freshness (order only, not in the score) | 0 to 2 | code, from the publish time |
| Relevance (gate, not added) | at least 2 of 3 | model |

A story needs 6.5 of 8 points. Freshness decides which one goes first, but does not rule a story out: until January 2027 it did, and most stories older than a few hours could not be published however good they were.

At most 3 stories a day, at least 3 hours apart. A story can wait for up to 48 hours after it came out. Titles, links and sources always come from the feed; the model cannot change them.

The daily top five uses the same scoring without the bar. Every stored story records the model and the version of the rules that judged it.

Each story can also carry one line on why it matters to a developer. The model writes it, and it is dropped if it contains a name or number that is not in the feed. Topics on the site come from the word lists in `config/topic.json`; a topic gets a page once it has 3 stories.

## How a failure shows

Each finished run writes what it did to `data/status.json`, and the [status page](https://mohabdelkarim.github.io/NexusFeed/status/) shows it. A daily check fails when no run has finished for 24 hours, nothing has been published for 5 days, too many feeds stop working, or the archive is lost. Before anything is committed or published, the data and the built files are checked; if they are damaged, the previous site stays online.

## Run your own

No server and no database: GitHub Actions runs it, and the repository stores the data.

1. Fork the repository.
2. Edit [`config/topic.json`](config/topic.json): name, topic, audience, keywords, feeds and rules.
3. Add a `GROQ_API_KEY` secret under Settings, Secrets and variables, Actions.
4. Under Settings, Pages, set the source to GitHub Actions.
5. Enable the workflows in the Actions tab, then follow [Scheduled runs](#scheduled-runs). Without that step a fork skips them.

Then delete the JSON files in `data/` to start with an empty archive. The first run creates them again.

### Run locally

```bash
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\Activate.ps1
pip install -r requirements.txt
cp .env.example .env             # then add your GROQ_API_KEY
python main.py                   # one curator run
python daily_digest.py           # top five
python check_feeds.py            # feed and silence check
python build_site.py             # writes the site to _site/
python -m unittest discover -s tests
```

## How well does it choose?

A hand-checked set of past and recent headlines lives in [`eval/`](eval). `python eval/run.py` measures the relevance gate against it. Current result: on 24 headlines it agrees on 21, and all 14 stories it let through were on topic (22 December 2026). That was measured with `gpt-oss-20b`; the current `gpt-oss-120b` has not been measured yet. The set is small, so treat this as a regression check, not a benchmark.

## Project notes

- [Three months of green runs and no output](docs/postmortem-silent-failure.md)
- [Audit and plan](docs/AUDIT_AND_PLAN.md)
- [Contributing](CONTRIBUTING.md)

## License

[MIT](LICENSE)

## Scheduled runs

The scheduled workflows run only in this repository. They commit under my account with a `PUSH_TOKEN` secret, and nothing is pushed if the token is missing or belongs to someone else.

To use them in a fork, put your own repository, login and name in the `if:` lines of the workflows and in `.github/owner-git.sh`, and your login in `.github/actions/alert/action.yml`. Then add a `PUSH_TOKEN` that can write to the repository and read your email addresses.
