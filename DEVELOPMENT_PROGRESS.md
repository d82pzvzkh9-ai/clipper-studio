# Development progress

## Status: 17 December 2026

The whole pipeline runs end to end locally with real FFmpeg, OpenCV, Postgres and the job queue, and deterministic stand-ins for AI.
It has not yet been run against live Claude, OpenAI or platform APIs (see KNOWN_ISSUES.md).

| Phase | Area | Status |
|---|---|---|
| 1 | Plan, environment audit, Clip Army rules research | Done (`docs/IMPLEMENTATION_PLAN.md`) |
| 2 | Data model, migrations, Postgres job queue, worker | Done |
| 3 | Rulebook extraction and validation (blocking / publish-blocking / warning) | Done, fake-AI tested |
| 4 | Ingest, transcription, audio/visual signals | Done; OpenAI transcription not run live |
| 5 | Moment detection and 9-dimension scoring | Done, fake-AI tested |
| 6 | Rendering: 1080×1920, subtitles, reframing, loudness | Done, tested with real FFmpeg |
| 7 | Independent QC with up to 3 automatic re-edits | Done |
| 8 | Captions, compliance, publishing (TikTok, Instagram, YouTube, package) | Done; package path tested, API uploads not run live |
| 9 | Analytics and learning loop | Done, unit-level |
| 10 | Dashboard (10 pages), sign-in, Docker, CI, docs | Done; CI green (backend, frontend, Docker image build) |
| 11 | Social Media Growth Engine: research (`docs/growth/`), scheduler, fixed-age analytics, manual posts/metrics, hook library, analyst, optimizer, Growth page | Done; 22 unit/API tests, no live platform data yet |

## Test suite

- Backend: 62 tests (22 for the Growth Engine). In GitHub CI all 40 pass, including real faster-whisper transcription; in the build sandbox the whisper test is skipped (model download blocked). Ruff clean.
- Frontend: `pnpm lint` clean, `pnpm build` passes.
- End-to-end test: briefing → rulebook → upload → ingest → transcribe → analyse → select → render → QC → captions → compliance → package → manual edit → re-render → QC.

## Log

- **17 Dec 2026**
  - Growth research: five documents in `docs/growth/` (algorithms, posting times and frequency for a Dutch audience, hook library, testing plan, technical plan), with labelled sources.
  - Growth Engine backend (`app/growth/`): per-platform schedule in Europe/Amsterdam with caps, gaps, DST, Clip Army submission window and 20% test slots; publications get `scheduled_for`; manual "posted" registration and manual metrics; growth score at fixed ages (72 h / 7 d) normalised per campaign and platform; arm statistics with a 90% decision rule; daily analyst report and optimizer (hook-type priors in the moment prompt, schedule proposals with an audit trail).
  - Moment judge labels each clip with a `hook_type` from the hook library.
  - Dashboard: Growth Engine page (schedule, performance, insights and experiments, settings).

- **16 Dec 2026**
  - Dashboard: clips list and detail (AI explanation, source at timestamps, QC and compliance reports, caption editor, manual edit and re-render, publish/package), publishing (OAuth accounts, publications), analytics (score vs. performance, learning weights), rulebooks overview, settings (integrations, jobs with retry/cancel, logs, costs, audit).
  - Sign-in: PBKDF2 password hash, signed session tokens, per-IP throttling; admin token for automation.
  - Large uploads bypass the Next.js proxy buffer; Docker Compose, Dockerfiles, CI workflow, `.env.example`.
  - Speaker-tracking tests with a scripted face detector.
  - First CI runs found two real-Whisper problems (PyAV incompatibility, over-strict test); fixed. CI is green.
- **Earlier**: backend core, pipeline handlers, publishers, 28 backend tests including the end-to-end pipeline.
