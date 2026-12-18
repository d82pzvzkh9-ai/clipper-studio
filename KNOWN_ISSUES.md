# Known issues and limitations

Last updated: 17 December 2026.

## Not yet verified against live services

| Area | Status | What is needed |
|---|---|---|
| Claude calls (rulebook extraction, moment judging, QC review, captions, content check) | **Run live on 17 Dec 2026** (Sportpoeder podcast, 25:41 episode): $1.04 in total, 2 of 3 clips passed QC and were packaged | — |
| OpenAI transcription | Not run live (the account had no credit; the pipeline now falls back to local Whisper on `insufficient_quota`) | OpenAI credit |
| Local transcription (faster-whisper) | **Run live** with `small` on the same episode: about 9 minutes on 4 CPU cores, free. Dutch word accuracy is mediocre (e.g. "wearables" → "werebos"); QC catches it and corrects the subtitles, at the cost of extra QC rounds | A larger model (`large-v3-turbo`) for better Dutch, at roughly 3× the CPU time |
| TikTok, Instagram, YouTube uploads and metrics | Written against the official docs (Content Posting API, Instagram Graph resumable Reels upload, YouTube resumable upload); never run live | Developer apps and test accounts (see SETUP_INSTRUCTIONS.md §7) |
| Docker images | Build in CI; the full compose stack has not been started end to end | A Docker host |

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

## Live test findings (17 December 2026)

Fixed in the same change: an unclear AI-editing rule or an inferred year blocked all processing; OpenAI "no credit" failed transcription instead of falling back; humor/emotion scores kept every sober podcast moment below the quality bar (0 of 9 selected); the subtitle-sync check paired common words with the wrong occurrence (reported ~2 s offsets on synced clips); QC subtitle corrections always came back empty (free-form dict in a structured output), so clips failed on the same words three times; phrase corrections and double punctuation; mentions that differ per platform were all added everywhere; the disclosure "#ad" appeared twice; the content check flagged the campaign's own required "#ad" as added advertising.

Downloading Whisper models needs `huggingface.co` plus its download hosts (`us.aws.cdn.hf.co`, `cas-bridge.xethub.hf.co`, `cdn-lfs.hf.co`) in restricted networks.

## Virality audit findings (17 December 2026, same episode)

A manual re-read of the whole episode found stronger moments than the first automatic pick (a controversial "is one glass of chocolate milk enough protein?" exchange, "rest is not recovery", a relatable sleep-tracker rant, an honest take on injury-free training). Fixed along the way: on-screen hook text for the first 3 seconds (`hook_text` in the edit plan, from the editor pass or set by hand); the reviewer asked to remove the mandatory "#ad" and to censor speech ("gezeik" → "gedoe"); subtitle-correction keys with punctuation inside never matched; two subtitle lines could show at once; a dangling word from the previous sentence opened clips; a QC retry after a manual edit could reuse an old job key and silently stall; the reviewer (which cannot hear the audio) can no longer fail a clip on subtitles when the measured WER against the re-transcription is 5% or less.

`large-v3-turbo` is now the default local model: on the test episode it transcribed 26 minutes in about 7 minutes on 4 CPU cores with far fewer Dutch errors than `small`.

QC on Sonnet costs about half of Opus but was noticeably less consistent (it flip-flopped on start points and spelling). Opus is the safer default for `qc_review`.

### Ad disclosure in the caption, not in the video

Per the user: the "#ad" disclosure is no longer burned into the video. It is always the first caption line (visible without tapping "more"), a hashtag disclosure is moved out of the caption body, and the paid-partnership toggle stays on. `BURN_IN_DISCLOSURE=true` brings back the on-screen label.
