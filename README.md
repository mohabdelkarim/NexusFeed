# NexusFeed

**AI and software news for developers.** 16 sources are read several times a day, every story is scored, and only those at 8.5 out of 10 or above are published.

[**Read the site**](https://mohabdelkarim.github.io/NexusFeed/) · [RSS](https://mohabdelkarim.github.io/NexusFeed/feed.xml) · [JSON feed](https://mohabdelkarim.github.io/NexusFeed/feed.json)

[![CI](https://github.com/mohabdelkarim/NexusFeed/actions/workflows/ci.yml/badge.svg)](https://github.com/mohabdelkarim/NexusFeed/actions/workflows/ci.yml)
[![Curator](https://github.com/mohabdelkarim/NexusFeed/actions/workflows/news_bot.yml/badge.svg)](https://github.com/mohabdelkarim/NexusFeed/actions/workflows/news_bot.yml)
![License: MIT](https://img.shields.io/badge/license-MIT-green)

<!-- POST_NOW_START -->
## Latest

- [Cognition brings its AI coding agent Devin to iPhone and iPad](https://techcrunch.com/2026/12/22/cognition-brings-its-ai-coding-agent-devin-to-iphone-and-ipad)<br><sub>TechCrunch, 22 Dec 2026</sub>
- [Fine-Tuning NVIDIA Nemotron 3.5 Decision for Model Handoff in Agents](https://huggingface.co/blog/nvidia/nemotron-decide-handoff)<br><sub>Hugging Face, 17 Dec 2026</sub>
- [OpenAI adds live video chat to ChatGPT](https://techcrunch.com/2026/12/18/openai-adds-live-video-chat-to-chatgpt)<br><sub>TechCrunch, 18 Dec 2026</sub>
- [Adding segmentation and text-free pointing to vLLM for Molmo 3](https://huggingface.co/blog/allenai/molmo3-vllm)<br><sub>Hugging Face, 17 Dec 2026</sub>
- [Who’s responsible for what an AI agent does with your money? No one’s sure](https://www.theverge.com/report/1057810/ai-agents-liability-banking-shopping-law)<br><sub>The Verge, 17 Dec 2026</sub>
- [You can talk to Muse on Meta’s AI smart glasses now](https://www.theverge.com/ai-artificial-intelligence/1057612/meta-ray-ban-ai-glasses-muse)<br><sub>The Verge, 16 Dec 2026</sub>
- [Try your Google AI Ultra plan in eligible coding agents](https://blog.google/innovation-and-ai/technology/developers-tools/google-ai-ultra-eligible-coding-agents)<br><sub>Google AI, 09 Dec 2026</sub>
- [Anthropic blocks Claude from cybersecurity research that could crack encryption](https://www.theverge.com/ai-artificial-intelligence/1052360/anthropic-claude-cryptography-encryption-research)<br><sub>The Verge, 08 Dec 2026</sub>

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
  C --> D[Code: freshness, source, total]
  D --> E{On topic and 8.5+}
  E -->|yes| F[Site, RSS, README]
  E -->|no| G[Dropped]
```

| Part | Points | Decided by |
|---|---|---|
| Novelty | 0 to 3 | model |
| Impact | 0 to 3 | model |
| Freshness | 0 to 2 | code, from the publish time |
| Source | 0.5 to 2 | code, from the source tier |
| Relevance (gate, not added) | at least 2 of 3 | model |

At most 3 stories a day, at least 3 hours apart. A story that has to wait loses freshness while it waits. Titles, links and sources always come from the feed; the model cannot change them.

The daily top five uses the same scoring without the 8.5 bar.

## Run your own

No server and no database: GitHub Actions runs it, and the repository stores the data.

1. Fork the repository.
2. Edit [`config/topic.json`](config/topic.json): name, topic, audience, keywords, feeds and rules.
3. Add a `GROQ_API_KEY` secret under Settings, Secrets and variables, Actions.
4. Under Settings, Pages, set the source to GitHub Actions.
5. Enable the workflows in the Actions tab.

The scheduled workflows use the verified publishing identity described below.

Then delete the files in `data/` to start with an empty archive.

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

A hand-checked set of past and recent headlines lives in [`eval/`](eval). `python eval/run.py` measures the relevance gate against it. Current result: on 24 headlines it agrees on 21, and all 14 stories it let through were on topic (22 December 2026). The labels were drafted with AI assistance and the set is small, so treat this as a regression check, not a benchmark.

## Project notes

- [Three months of green runs and no output](docs/postmortem-silent-failure.md)
- [Audit and plan](docs/AUDIT_AND_PLAN.md)
- [Contributing](CONTRIBUTING.md)

## License

[MIT](LICENSE)

## Scheduled publishing

Scheduled Git writes require the repository secret `PUSH_TOKEN`. The workflow checks the account, primary verified email, remote and branch before publishing through the GitHub CLI. A missing or mismatched credential stops publication. Checkout credentials are never reused for pushes.

For a fork, review the repository and owner checks in the workflow and `.github/owner-git.sh` before enabling scheduled writes. Use a token limited to the intended repository with Contents read/write and Email addresses read. Grant issue or pull request permissions only if you use those features.
