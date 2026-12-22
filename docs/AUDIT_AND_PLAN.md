# NexusFeed: audit and plan

Audit date: 2026-12-22, at commit `f9e9611`. Status: **implemented on 2026-12-22.** The findings below describe the code before that change.

## Verdict

The pipeline runs and publishes, and its state handling is sound. Three things hold it back: the topic
filter lets unrelated stories through, most scheduled runs never fire, and the output has no
format that a reader can subscribe to.

## Evidence

| Check | Result |
|---|---|
| Unit tests | 20 of 20 pass; no test covers `main()`, the topic filter, the digest or a failing Groq call |
| Feeds | 13 of 15 return entries newer than 7 days; Microsoft AI is stale, VentureBeat returns HTTP 429 |
| Scheduled curator runs, 24 Nov to 18 Dec | 20 ran out of 80 configured |
| Stories cleared since 12 Nov | 21, of which 2 are plainly off topic |
| Dependencies | `requests` 2.32.3 has 2 known advisories, fixed by 2.33.0 |
| Secrets in git history | No Groq, Telegram, Slack or GitHub token patterns found |
| Traffic, 8 to 21 Dec | 0 page views, 0 referrers, 0 stars, 0 forks |

## Findings

### P0: wrong or missing output

1. **The topic filter matches substrings.** `contains_topic_keyword` finds "ai" in "rep**ai**rable" and
   "ide" in "v**ide**o". The Fairphone 6 Plus discount (9.0) and a Black Friday deals list (8.5) were
   both published as AI news.
2. **The scoring prompt has no relevance criterion.** Novelty, impact, freshness and source can all be
   high for a story that is not about AI or software.
3. **The best story is chosen before local scores are applied.** The model picks `best_index`, then only
   that article gets the deterministic freshness and source scores. A better candidate can lose.
4. **Held stories keep their old freshness score.** The Nemotron story was published 23 hours after
   release with 1.5 freshness points; recomputed it scores 7.0, below the 8.5 bar.
5. **Most cron slots do not run.** Every slot is at minute 0, when GitHub Actions is busiest. There is
   also no coverage from Saturday to Monday, while articles older than 24 hours are discarded.

### P1: reliability and trust

6. **Failures can go unseen.** From mid August to 12 November every sampled run hit Groq HTTP 400 and
   still ended green, so nothing was published. Scoring failures now exit 1, but the Slack secrets
   that the alert steps need are not configured.
7. **The digest trusts model output.** Titles, URLs, sources and dates are not checked against the
   candidates. One published summary attributes a signing key to GitHub where the headline points to Redis.
8. **Feed titles reach the README unescaped.** Brackets and HTML in a title can break the page or inject
   links and images.
9. **No CI on push or pull request.** Tests only run inside the scheduled bot job.
10. **The digest does not retry on 5xx or network errors**, and ignores the red flag list.
11. **Slack text contains a literal `\n`**, because bash does not expand it inside double quotes.

### P2: product and maintenance

12. **No subscribable output.** There is no RSS feed, site or archive; `latest_digest.json` is not linked
    from the README, and only 20 stories are retained.
13. **"Daily" digest runs twice a week.**
14. **Automated commits use a personal author identity** and outnumber human commits by about 8 to 1.
15. **`news_bot.py` holds about 1,600 lines**, with duplicated date, title and Groq code elsewhere.
16. **Repository page:** the homepage link points to itself; no releases, social image or contributing guide.

## Plan

Each phase is one pull request and can be reverted alone.

### Phase 1: correct output

- Match keywords on word boundaries and add a required `relevance` score with a minimum.
- Apply local scores to every candidate, then choose the best in code.
- Recompute freshness before promoting a held story, and expire it after 24 hours.
- Validate digest entries against the candidate list; take title, URL, source and date from the feed.
- Escape titles. Remove the two off-topic stories from published state.
- Upgrade `requests` to 2.33.0 or later.

Done when: regression tests cover each published mistake above and all tests pass.

### Phase 2: dependable operation

- Move cron to off-peak minutes, run a small number of slots every day, and widen the article window
  to cover the longest expected gap.
- Add a CI workflow for pushes and pull requests: tests, lint, dependency audit.
- On failure, open or update one GitHub issue; this needs no extra secret. Also alert if nothing has been
  published for 5 days.
- Replace the VentureBeat and Microsoft feeds, or drop them.
- Commit state as `github-actions[bot]`.

Done when: two consecutive weeks have a run every day and a forced failure opens an issue.

### Phase 3: something to subscribe to

- Publish a GitHub Pages site with the latest stories, the reason each one cleared, and an archive.
- Generate `feed.xml` and a JSON feed, and link both from the README.
- Rewrite the top of the README: what it is, live link, subscribe link, sample output.
- Set the homepage URL and social image, and tag v1.0.0.

Done when: the feed validates and the site passes accessibility and mobile checks.

### Phase 4: structure and reach

- Split the code into `feeds`, `scoring`, `state`, `render` and `digest`, with sources in a config file so
  that others can fork it for their own topic.
- Build a small labelled set of past stories and report selection precision.
- Write one technical article on the silent three-month failure and how it was fixed.

Done when: a fork can change topic by editing one file, and precision is stated in the README.

## Rollback

Revert the phase's merge commit. State files are versioned, so any earlier state can be restored from git.
