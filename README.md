# Bluesky & Mastodon Daily Poster (v4.37.0)

![Daily Post](https://github.com/askfredbv/bluesky-bot/actions/workflows/daily_post.yml/badge.svg)

An automated bot that posts to **Bluesky** (@askfred.be) and **Mastodon** twice a day. Most posts are a single short post; a story that needs more room becomes a short thread.

Direction: [`docs/PLAN_2027.md`](docs/PLAN_2027.md). Open queue: [`docs/BACKLOG.md`](docs/BACKLOG.md).

## What it does

- **Morning, the Curator:** reads AI/tech RSS feeds, scores them, and writes a take on the most consequential item, not a summary.
- **Afternoon, the Mentor and the Strategist on alternate days:** the Mentor writes on working life, change and adoption, the Strategist on the longer horizon. The subject comes from the day's material first: a Pioneer post on computing history (on its anniversary, or by chance), otherwise a news item the morning did not use. Fixed topic pools are the fallback.
- **Strategist as stand-in:** it also covers a morning with too little news.

The voice is first-person and dry: no hype, no reader-bait questions, no day-of-week openers, no teasers, at most two hashtags. English only.

## How it works

```
cron-job.org → GitHub Actions (workflow_dispatch)
  → fetch + score RSS feeds     (src/news.py)
  → generate via model chain    (src/agents.py → src/llm.py)
  → post to Bluesky + Mastodon  (src/broadcasters.py)
```

Runs are at 09:00 and 19:00 Belgian time. `schedule-health.yml` warns on a missing or skipped run and fails when a day had no post at all.

- **Scoring:** source tier, launch signals, momentum, technical depth, time decay, topic cooldown and cross-source consensus. The model picks one item from a source-mixed shortlist.
- **True to the source:** a post may claim only what its source says. A second model checks every news and Pioneer post; a rejected draft is rewritten, and if none passes, nothing is posted. A Pioneer run is the exception: it then posts the hand-checked card itself, with its link. Whether a Pioneer entry is itself true is checked by hand.
- **Models:** `claude-sonnet-5-5` → `claude-haiku-5-5` → `gemini-3.8-flash` → `gemini-3.6-flash`. `ANTHROPIC_CHAIN_POSITION = "fallback"` puts Gemini first. Without `ANTHROPIC_API_KEY` the chain is Gemini-only.
- **Voice:** the writing samples live in `src/config.py`; [`docs/VOICE_AUDIT.md`](docs/VOICE_AUDIT.md) describes the independent critique.
- **Images:** Mentor and Strategist posts may carry a generated illustration (Gemini). Curator posts use a link card.
- **Mastodon only:** 1–2 discovery hashtags (`MASTODON_TAGS_ENABLED`), "1/2" numbering on threads, and the source link in the text.
- **Reliability:** one platform failing does not block the other. A partial delivery ends the run red; do not re-run it, a re-run writes a new post.
- **Replies:** the bot does not answer people. Mention handling and proactive replies are in the code but switched off.
- **Telemetry:** `post_metrics.json`, `feed_health.json` and `growth.json` in a private Gist. Nothing reads them back into a decision. A broken or stale feed opens a `feed-health` issue.

## Setup

### Secrets

Add these to the `production` environment (`Settings > Environments > production`), **not** as repository secrets: that environment deploys from `main` only, while a repository secret is readable from any branch (#287). A job that reads a secret declares `environment: production`; a test enforces it.

| Secret | Required | Description |
| :--- | :--- | :--- |
| `GEMINI_API_KEY` | Yes | Google AI Studio key: images, and fallback text |
| `ANTHROPIC_API_KEY` | Optional | Writes the posts. A dead key does not fail the run; it only shows in the `model_used` log line. Use a workspace-scoped key |
| `BLUESKY_USERNAME` | Yes | Your Bluesky handle |
| `BLUESKY_APP_PASSWORD` | Yes | Bluesky app password |
| `MASTODON_ACCESS_TOKEN` | Optional | Mastodon access token |
| `MASTODON_API_BASE_URL` | Optional | e.g. `https://mastodon.social` |
| `GIST_TOKEN` | Yes | GitHub PAT with `gist` scope |
| `GIST_ID` | Yes | ID of the private state Gist |

### Run and test locally

```bash
pip install -r requirements-dev.txt
python main.py   # needs a .env, see .env.example
pytest
```

The test, type and coverage gates are listed in [`AGENTS.md`](AGENTS.md), "Build / test".

### Dependencies

Declared in `pyproject.toml`, pinned with hashes in `requirements.txt` (production) and `requirements-dev.txt` (CI and local). Regenerate them with the commands in [`AGENTS.md`](AGENTS.md): on Linux and Python 3.11, or CI rejects them. Dependabot proposes updates weekly; major versions are a manual decision. `dependency-audit.yml` checks for known vulnerabilities daily.

## Customisation

The main levers are in `src/config.py`:

- `RSS_FEEDS`, `SOURCE_TIERS`: feeds and their weights
- `MENTOR_TOPICS`, `SECONDARY_TOPICS`: fallback topic pools
- `SYSTEM_INSTRUCTIONS_CURATOR`, `SYSTEM_INSTRUCTIONS_MENTOR`: voice and instructions
- `ANTHROPIC_MODELS`, `GEMINI_MODEL_PRIORITY`, `ANTHROPIC_CHAIN_POSITION`: the model chain
- `IMAGE_MODEL`, `IMAGE_GENERATION_PROBABILITY`: images
- `MOMENTUM_PRODUCTS`, `CONSENSUS_SYNERGY_BONUS`: scoring bonuses

`POST_JITTER_MIN_SECONDS` and `POST_JITTER_MAX_SECONDS` set the pre-post delay.

## Project structure

```
main.py             orchestrator and pipeline stages
src/                content, model chain, broadcasting, news, state, network safety
data/pioneers.json  computing-history entries
scripts/            audits and diagnostic probes
tests/              pytest suite
docs/               plan, backlog, releasing, voice audit
.github/workflows/  daily post, checks, audits, probes
```

## License

MIT. Built by [Frederik Van Hecke](https://askfred.be).
