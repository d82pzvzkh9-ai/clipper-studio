# Known issues and limitations

Last updated: 16 December 2026.

## Not yet verified against live services

| Area | Status | What is needed |
|---|---|---|
| Claude calls (rulebook extraction, moment judging, QC review, captions, content check) | Code paths covered by tests with deterministic fakes; never run against the real API | `ANTHROPIC_API_KEY` for a live run |
| OpenAI transcription | Not run live | `OPENAI_API_KEY` |
| Local transcription (faster-whisper) | Test is skipped here: the build environment cannot reach huggingface.co to download weights | Works on a machine with internet access |
| TikTok, Instagram, YouTube uploads and metrics | Written against the official docs (Content Posting API, Instagram Graph resumable Reels upload, YouTube resumable upload); never run live | Developer apps and test accounts (see SETUP_INSTRUCTIONS.md §7) |
| Docker images and CI workflow | Written, not yet built or run here | Docker host / first push to GitHub |

## Platform limits (by design, not bugs)

- TikTok: an unaudited app can only post as `SELF_ONLY` (private). Public posting needs TikTok's app audit.
- YouTube: unverified API projects upload as private; the default quota allows roughly 6 uploads per day.
- Instagram needs a Professional account and must be able to fetch the video from a public HTTPS URL (`PUBLIC_MEDIA_BASE_URL`).
- Clip Army campaign pages are behind a login, so briefings are pasted into the dashboard. The tool does not log in or scrape.
- Clip Army has no public rule about AI-assisted editing. Until a briefing says AI editing is allowed, every campaign is blocked from publishing (packages can still be built for review).

## Technical limitations

- **Face detection** uses OpenCV Haar cascades by default. They miss profile and small faces. A YuNet ONNX model can be used by setting `FACE_MODEL_PATH` (it could not be downloaded in the build environment). OpenCV is pinned below 5 because 5.x drops the bundled Haar files.
- **Speaker selection** uses mouth-region motion, face size and stickiness. There is no true speaker diarization, so two people talking over each other can cause an early or late cut.
- **Laughter detection** is a heuristic on audio energy and spectral shape, not a trained classifier.
- **Subtitle accuracy check** re-transcribes the rendered clip. If transcription is unavailable, QC records a warning instead of failing.
- **Login throttling** is in memory per API process; it resets on restart and isn't shared across several API replicas.
- **Uploads through the Next.js proxy** are buffered in memory (limit set to 512 MB). For large files set `NEXT_PUBLIC_DIRECT_API_URL` locally, or route `/api/*` to the API at the reverse proxy in production.
- **Single operator.** There is one dashboard account; no roles or multi-user support yet.
- **Retention** deletes source videos of ended campaigns after the configured number of days (licence requirement). There is no automatic backup of source files before that; keep your own originals if you need them.
