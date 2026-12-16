# Clipper Studio — Implementation Plan (Phase 1)

_Last updated: 2026-12-16_

## 1. Environment audit

| Item | Found | Use |
|---|---|---|
| CPU / RAM / GPU | 4 cores, 15 GB, **no GPU** | Local Whisper must be CPU (`faster-whisper` int8) or use the OpenAI API |
| Python | 3.13 + `uv` | Backend (FastAPI, SQLAlchemy 2, Alembic) |
| Node | 22 + pnpm | Frontend (Next.js 15, TypeScript, Tailwind) |
| FFmpeg | 6.1.1 (libx264, libass, loudnorm) | All cutting, reframing, subtitles, normalisation |
| PostgreSQL | 16 server + client | Primary database **and** durable job queue |
| Redis | 7 | Optional (rate-limit buckets / cache); not required |
| Docker | client only, no daemon | `docker-compose.yml` shipped for production, not used in dev here |
| Fonts | Inter, DejaVu | Subtitle font (Inter Bold/ExtraBold) |
| GitHub | not connected yet | Code lives locally + snapshot in project files until a repo is chosen |

## 2. Clip Army research (public sources)

Clip Army is the Dutch clipping marketplace at **cliparmy.nl** (Oxygen Software V.O.F., Amersfoort). Clippers pick a campaign, clip released source material, post on their **own** TikTok / Instagram / YouTube accounts and are paid **per 1,000 verified views** (roughly €1–€5 per 1k). The Academy is a free Skool community (`skool.com/cliparmy`). Campaign pages and briefings sit **behind login** (`/campaigns` redirects to `/auth`), so campaign rules must be supplied by the user (pasted briefing, PDF, screenshot text) and are parsed into a rulebook — never guessed.

Rules from the public **Algemene voorwaarden voor Clippers, v1.1 (16 June 2026)** that the system enforces globally:

| Art. | Rule | How Clipper Studio enforces it |
|---|---|---|
| 3 | Campaign briefing overrides general terms for that campaign | Rulebook = global baseline ⊕ campaign briefing (campaign wins), with provenance per field |
| 4 | Min. age 16; beta: KvK-registered clippers invoice via platform | Settings checklist; not automatable |
| 5 | One account per person; verification code in bio | Manual step, shown in onboarding |
| 6/7 | Use **only** material released for that campaign, only as the briefing allows | Source videos must be attached to a campaign and marked "approved source"; nothing else can be ingested for it |
| 7 | Clip must be an **own, recognisable edit**; no reposting existing clips or copying other clippers | Originality QC check (own cut, subtitles, framing); duplicate detection by perceptual hash against own history |
| 7 | Creator/brand must be **recognisable in frame or named**, unless briefing says otherwise | QC "subject visible" check + caption must name creator/brand |
| 7 | Only clips **posted after joining** the campaign count | Publish blocked before campaign start date / join date |
| 7 | Ad disclosure **clear and immediately visible, without scrolling or clicking** (Reclamecode Social Media & Influencer Marketing, ACM); campaign may prescribe exact text | Disclosure is mandatory: burned-in on-screen label for the first seconds + first line of caption + platform paid-partnership toggles where the API supports it (TikTok `brand_content_toggle`). Campaign-prescribed text used verbatim |
| 7 | No unlawful, misleading, hateful, discriminatory, violent, sexually explicit content | Compliance check by Claude on transcript + frames; hard fail |
| 7 | Clipper responsible for platform rules, strikes, copyright | No added music/SFX/stock assets; platform policy checks |
| 7 | **No view bots, bought views, fake accounts, artificial engagement** | System has no engagement features at all; analytics are read-only |
| 8 | Material licensed only for campaign duration; unreleased material **confidential** | Private object storage, signed URLs, retention/deletion job after campaign end |
| 9 | Views counted only for approved clips; unnatural views discarded | Clip submission to Clip Army is manual; system exports a submission list (links) |
| 10 | Paid until campaign budget is exhausted | Rulebook stores budget/end-date; automation stops when campaign ends |

**AI editing:** the public terms contain no rule for or against AI-assisted editing. Per the spec ("never invent requirements") the rulebook field `ai_editing_permission` defaults to **`unknown`**, which blocks automatic publishing (rendering is still allowed) until the user confirms it from the briefing or with Clip Army support. TikTok's `is_aigc` flag is meant for AI-*generated* realistic media; we cut real footage, so it stays `false` unless the rulebook says otherwise.

## 3. Platform API reality (affects "autonomous publishing")

| Platform | API | Key constraint |
|---|---|---|
| TikTok | Content Posting API `/v2/post/publish/creator_info/query/`, `/v2/post/publish/video/init/`, `/v2/post/publish/status/fetch/` | **Unaudited apps can only post `SELF_ONLY` (private).** Public direct posting needs TikTok's app audit. 6 req/min per token. Must show creator-info privacy options; `brand_content_toggle` for paid partnership |
| Instagram | Graph API: `POST /{ig-user}/media` (`media_type=REELS`) → poll `status_code` → `POST /{ig-user}/media_publish` | Professional (Business/Creator) account; `instagram_business_content_publish`; rolling 24-h publish limit (queried live via `content_publishing_limit`) |
| YouTube | Data API v3 `videos.insert` (resumable), `videos.list` for processing status | 10,000 units/day default, upload ≈ 1,600 units → ~6 uploads/day. **Unverified API projects upload as private** until Google's audit. `status.containsSyntheticMedia` disclosure field |

Until audits are passed the system publishes **privately / as drafts** and produces a ready-to-post package. It never reports "published" without platform confirmation.

## 4. Architecture

```
Next.js dashboard  ──REST──▶  FastAPI (api)  ──▶ PostgreSQL (data + job queue)
                                     │                       ▲
                                     ▼                       │
                              Object storage  ◀──  Worker(s): pipeline stages
                              (local FS / S3)        ingest → transcribe → analyse
                                                     → score → render → QC
                                                     → caption → publish → metrics
```

**Deliberate deviation from n8n:** the core pipeline runs on a Postgres-backed durable job queue (`SELECT … FOR UPDATE SKIP LOCKED`) inside the Python worker. Reasons: idempotency keys and resumability live in the same transaction as the data, no extra service to secure, easier to test. n8n remains optional for notifications (a webhook is emitted on serious failures and can feed n8n, Slack, email).

### Backend modules (`backend/app/`)
- `core/` config (env vars only), logging, security (Fernet encryption of OAuth tokens), storage abstraction (local / S3).
- `db/` SQLAlchemy models + Alembic migrations.
- `jobs/` queue, worker loop, retry with exponential backoff, leases for crash recovery, idempotency keys, cost ledger.
- `compliance/` rulebook schema, briefing parser (Claude, structured output), validator, gatekeeper.
- `ingest/` probe, audio extraction, scene detection, frame sampling.
- `transcribe/` providers: OpenAI `whisper-1` (word timestamps) and local `faster-whisper`.
- `analysis/` audio features (loudness, pauses, laughter-like bursts), visual (faces, motion, scene cuts), Claude moment finder (chunked transcript + signals + frames), scoring, dedup.
- `render/` reframing (face tracking → crop path), subtitle builder (ASS, word highlighting, safe zones), silence trimming, loudnorm, platform presets.
- `qc/` independent second pass (different prompt + programmatic checks), auto re-edit loop (max 3).
- `captions/` per-platform metadata.
- `publish/` TikTok, Instagram, YouTube clients + OAuth, idempotent publish records, status polling.
- `analytics/` metrics fetchers, performance model feeding back into scoring weights.

### Data model (main tables)
`campaigns`, `rulebooks` (versioned), `rule_sources`, `source_videos`, `transcripts`, `analysis_runs`, `moments` (+ scores), `clips`, `clip_renders` (per platform), `qc_reports`, `compliance_reports`, `captions`, `social_accounts` (encrypted tokens), `publications`, `metrics_snapshots`, `jobs`, `job_events`, `audit_log`, `cost_ledger`, `notifications`.

### Pipeline status flow per clip
`candidate → selected → rendering → rendered → qc_passed | qc_failed(retry ≤3) → FAILED`
`→ compliance_passed | blocked → captioned → publish_queued → publishing → published (platform-confirmed) | publish_failed`

## 5. Phases and deliverables

| Phase | Deliverable | Done when |
|---|---|---|
| 1 | This plan, research, architecture | ✔ |
| 2 | Monorepo, Postgres schema + migrations, FastAPI skeleton, job queue, Next.js dashboard with 10 pages wired to API | `make dev` runs API + worker + web; tests pass |
| 3 | Campaign CRUD, rulebook editor, Claude briefing parser, compliance validator, rule-refresh job | Missing/contradictory rule blocks the campaign with a clear report |
| 4 | Upload/URL ingest, ffprobe, audio extraction, transcription providers | A real video produces a word-timestamped transcript |
| 5 | Audio + visual signals, Claude moment finder, 9-axis scoring, dedup, ranking | Moments stored with reasons and scores |
| 6 | FFmpeg renderer: 1080×1920 H.264/AAC, face-tracked reframing, ASS subtitles, loudnorm, disclosure overlay | Rendered MP4 passes ffprobe spec checks |
| 7 | QC: programmatic + independent Claude review with frames, auto re-edit ≤3 | Failed clips never reach publish |
| 8 | TikTok / Instagram / YouTube OAuth + publishing + status tracking, package export | Real post with test account (private) confirmed by platform |
| 9 | Metrics polling, analytics page, learning loop on moment types | Scores adapt per campaign/platform |
| 10 | "Start automation" orchestration, end-to-end test on sample video, docs | One click runs campaign → clips → (private) publish |

## 6. What the user must provide (only when needed)
- **Phase 3+:** `ANTHROPIC_API_KEY`.
- **Phase 4:** `OPENAI_API_KEY` (or accept slower local CPU transcription).
- **Phase 8:** TikTok developer app (client key/secret), Meta app with Instagram product, Google Cloud project with YouTube Data API OAuth client; then account authorisation via OAuth in the dashboard.
- **Per campaign:** the briefing text from the logged-in Clip Army campaign page and the source videos (or download links).
- **Decisions:** where the code lives (GitHub repo), and confirmation of Clip Army's stance on AI-assisted editing.

## 7. Cost controls
- Transcribe once per source (hash-keyed cache).
- Claude: cheap model for chunk scanning, strongest model only for final ranking and QC; prompt caching on rulebook/system prompts; token + € ledger per campaign with a configurable budget cap that pauses jobs.
- Frames: sampled at low resolution only around candidate windows.
