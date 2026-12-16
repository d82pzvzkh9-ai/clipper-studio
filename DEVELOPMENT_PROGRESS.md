# Development progress

## Status: 16 December 2026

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

## Test suite

- Backend: 40 tests. In GitHub CI all 40 pass, including real faster-whisper transcription; in the build sandbox the whisper test is skipped (model download blocked). Ruff clean.
- Frontend: `pnpm lint` clean, `pnpm build` passes.
- End-to-end test: briefing → rulebook → upload → ingest → transcribe → analyse → select → render → QC → captions → compliance → package → manual edit → re-render → QC.

## Log

- **16 Dec 2026**
  - Dashboard: clips list and detail (AI explanation, source at timestamps, QC and compliance reports, caption editor, manual edit and re-render, publish/package), publishing (OAuth accounts, publications), analytics (score vs. performance, learning weights), rulebooks overview, settings (integrations, jobs with retry/cancel, logs, costs, audit).
  - Sign-in: PBKDF2 password hash, signed session tokens, per-IP throttling; admin token for automation.
  - Large uploads bypass the Next.js proxy buffer; Docker Compose, Dockerfiles, CI workflow, `.env.example`.
  - Speaker-tracking tests with a scripted face detector.
  - First CI runs found two real-Whisper problems (PyAV incompatibility, over-strict test); fixed. CI is green.
- **Earlier**: backend core, pipeline handlers, publishers, 28 backend tests including the end-to-end pipeline.
