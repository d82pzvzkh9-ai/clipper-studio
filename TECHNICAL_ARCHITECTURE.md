# Technical architecture

## Overview

```
 Browser ──► Next.js dashboard (frontend/) ──/api rewrite──► FastAPI (backend/app/main.py)
                                                              │
                                PostgreSQL ◄──────────────────┤  campaigns, rulebooks, sources, moments, clips,
                                (data + job queue)            │  QC/compliance reports, publications, metrics,
                                     ▲                        │  jobs, logs, audit trail, costs
                                     │ FOR UPDATE SKIP LOCKED │
                                Worker (app/jobs/worker.py) ──┴─► Claude API · OpenAI Whisper / faster-whisper
                                     │                            FFmpeg · OpenCV · TikTok / Instagram / YouTube APIs
                                     ▼
                           Media store (local disk or S3-compatible bucket)
```

- **No n8n dependency.** The job queue lives in Postgres (`jobs` table). It gives retries with backoff, leases for crash recovery,
  idempotency keys, cancellation and a `blocked` state for problems that need a person. Warnings and errors can be pushed to an
  n8n or Slack webhook (`NOTIFY_WEBHOOK_URL`), and the API accepts `ADMIN_TOKEN` so n8n can call it.
- **Secrets** come only from environment variables. Platform OAuth tokens are encrypted at rest with Fernet (`ENCRYPTION_KEY`).
- **Campaign material is untrusted.** Every Claude call wraps briefings and transcripts in an explicit "data, not instructions" notice,
  and outputs are parsed into Pydantic schemas.

## Pipeline (job types)

| Stage | Job | What it does |
|---|---|---|
| Rules | `campaign.extract_rules` | Claude extracts a structured rulebook from the pasted briefing plus the Clip Army terms. Each field records the evidence it came from; anything not stated stays `unknown`. `validate_rulebook` marks issues as `blocking`, `publish_blocking` or `warning`. A campaign with blocking issues cannot start. |
| | `maintenance.rules_refresh` | Daily re-check of rule sources that have a URL. |
| Start | `campaign.start` | Queues ingest for every approved source. |
| Ingest | `source.ingest` | Download (direct links, Google Drive, Dropbox; platform pages are refused) or upload, SHA-256 dedupe, ffprobe. |
| Transcribe | `source.transcribe` | Whisper with word timestamps (OpenAI `whisper-1` in 10-minute chunks, or local faster-whisper). |
| Analyse | `source.analyze` | Audio signals (energy bursts, laughter-like events, pauses), scene cuts, faces. A fast model scans the transcript in overlapping chunks for candidates; the strong model judges each one with sampled frames and gives 9 scores (hook, entertainment, humor, unexpectedness, emotional impact, context clarity, visual interest, retention, campaign suitability). Boundaries are snapped to sentence ends. Signals are checkpointed so a retry doesn't repeat paid work. |
| Select | `campaign.select` | Dedupe overlapping moments, apply the quality bar (`min_overall`), per-source and per-campaign limits, create clips. |
| Render | `clip.render` | 1080×1920 H.264/AAC, 30 fps. Long pauses shortened (never across reactions), speaker tracking crop or blurred-background fit, ASS subtitles with active-word highlight, ad disclosure pill, EBU R128 loudness (-14 LUFS), thumbnail, perceptual-hash duplicate check. |
| QC | `clip.qc` | Independent checks: resolution, codecs, duration limits, loudness, black/frozen frames, re-transcription vs. subtitles (WER), subtitle safe area, face visibility, and a Claude review of sampled frames. A failing clip gets automatic fixes and is re-rendered, at most 3 attempts, then `failed` with a notification. Failed clips can never be published. |
| Captions | `clip.captions` | Per-platform caption: disclosure first, required hashtags and mentions from the rulebook, YouTube title + #Shorts. |
| Compliance | `clip.compliance` | Per platform: rulebook status, dates, joined flag, AI-editing permission, duration, disclosure present and visible, required tags, platform limits, content restrictions. |
| Publish | `publish.start`, `publish.poll` | Re-runs the compliance gate, then uploads through the official API. Status becomes `published` only after the platform confirms it. |
| | `publish.package` | Zip with video, caption, thumbnail and a checklist for manual upload. |
| Metrics | `maintenance.metrics_poll`, `maintenance.publication_status` | Hourly. Feeds the learning loop. |
| Housekeeping | `maintenance.retention` | Deletes stale working files daily. For ended campaigns it deletes the source videos after `retention_days_after_end` (default 7, per campaign), because the Clip Army licence to the material ends with the campaign (Art. 8). Rendered clips, reports and the audit trail are kept. |

## Learning loop

`app/services/learning.py` computes a performance index per published clip (views, engagement, retention, normalised per platform).
With enough data it correlates each score dimension with performance and nudges the scoring weights (bounded ±40%), and adds a
small bonus or penalty per moment category. Both are stored per campaign and globally and are used by the next analysis.

## Growth Engine

`app/growth/` decides when and how often to post and learns from results (design: `docs/growth/GROWTH_ENGINE_TECHNICAL_PLAN.md`).
`scheduler.reserve()` puts a publication in status `scheduled` at the next free slot (local time zone, daily cap, minimum gap,
user availability minus the Clip Army submission window, campaign end) and the publish job is delayed until then.
`analytics.rows()` compares posts at fixed ages; `stats` gives per-option probabilities; `analyst` writes `growth:insights`;
`optimizer` writes `growth:priors` (fed into the moment prompt) and `growth_decisions` (schedule changes, applied by the user
or automatically when enabled). Daily job: `maintenance.growth_analyze`. API: `/api/growth/*`.

## Publishing safety

- Manual publishing needs a click and a confirmation in the dashboard; automatic publishing is off by default per campaign.
- `publish.start` refuses to run unless the clip is `ready`, its latest compliance report for that platform passed, the rulebook is valid,
  the campaign is joined and inside its dates, and AI editing is not `unknown` or `forbidden`.
- Unaudited TikTok apps and unverified YouTube projects can only post privately; the code does not try to bypass that.

## Authentication

Single operator. `POST /api/auth/login` checks the password against `ADMIN_PASSWORD_HASH` (PBKDF2-SHA256, 600k iterations) and
returns an HMAC-signed session token (72 h by default). Failed attempts are throttled per IP. `ADMIN_TOKEN` is accepted as a bearer token
for automation. Media URLs carry the token as a query parameter because `<video>` tags cannot send headers.

## Code map

```
backend/app/
  config.py           settings from env
  security.py         encryption, password hashing, sessions, require_admin
  storage.py          local / S3 storage, signed media URLs
  models.py           SQLAlchemy models (migrations in backend/migrations)
  jobs/               queue.py (claim, retry, backoff), worker.py, handlers.py (all pipeline stages)
  ai/claude.py        structured() wrapper: budgets, prompt caching, cost ledger, refusals
  services/           rulebook, ingest, media, transcribe, signals, moments, render, qc, captions, learning
  publish/            tiktok.py, instagram.py, youtube.py, registry.py
  api/routers/        auth, campaigns, sources, clips, system
frontend/src/
  app/                one folder per dashboard page
  components/         Shell, ui kit, RulebookPanel, SourcesPanel, MomentCard, ClipGrid
  lib/                api client + polling hook, types
```

## Models

`CLAUDE_MODEL` (default `claude-opus-5-5`) judges moments, reviews QC frames and extracts rulebooks.
`CLAUDE_FAST_MODEL` (default `claude-sonnet-5-5`) scans transcripts and writes captions. Calls use structured outputs and the
server-side refusal fallback, and every call is recorded in `cost_entries`. A campaign stops making AI calls when it reaches its budget.
