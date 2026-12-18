# Development roadmap

## Next (needs credentials from the owner)

1. **Live AI run** with `ANTHROPIC_API_KEY` and `OPENAI_API_KEY` on one real podcast episode: check rulebook extraction on a real Clip Army briefing, moment quality, QC review and cost per hour of source video. Tune prompts and the quality bar from what comes out.
2. **Platform sandbox tests**: TikTok (private/draft), YouTube (private), Instagram (test account) uploads and status polling.
3. **Docker build and first CI run** on GitHub.

## Then

- Growth Engine next stages (see `docs/growth/GROWTH_ENGINE_TECHNICAL_PLAN.md`): YouTube Analytics API retention, A/B arms for subtitle and title style, competitor observation log, screenshot reading for manual metrics.

- Better face detection: ship a YuNet model (or another permissive detector) in the image instead of Haar cascades.
- Speaker diarization (e.g. from audio embeddings) to improve who-is-speaking crops.
- A review queue: approve or reject ready clips in bulk before packaging/publishing.
- Multi-user accounts with roles, and login throttling shared through Postgres.
- Per-campaign brand styles for subtitles (font, colours, position presets).
- Hosted deployment guide (only when the owner authorises a public deployment).

## Out of scope by policy

- Logging in to or scraping Clip Army, TikTok, Instagram or YouTube.
- Fake engagement, view bots, or anything that bypasses platform review or limits.
- Publishing without platform confirmation being reported as published.
