"""Speech-to-text with word-level timestamps.

Providers
* `openai`: OpenAI `whisper-1` with `timestamp_granularities=["word","segment"]`.
  Audio is split into ≤10-minute mono MP3 chunks (well below the 25 MB limit).
* `local`: `faster-whisper` on CPU (no API cost, slower). Install with
  `uv sync --extra local-whisper`.

Output format (stored in `transcripts`):
  words    = [{"w": str, "s": float, "e": float, "p": prob|None}]
  segments = [{"id": int, "s": float, "e": float, "text": str}]
"""

from __future__ import annotations

from pathlib import Path

from app.config import get_settings
from app.services.media import extract_audio, probe, read_pcm

CHUNK_SECONDS = 600
OPENAI_USD_PER_MIN = 0.006


class TranscriptResult(dict):
    pass


def transcribe(video: Path, work: Path, *, provider: str | None = None, language: str | None = None,
               progress=None) -> tuple[dict, float]:
    """Returns (result, cost_usd)."""
    provider = provider or get_settings().transcription_provider
    if provider == "openai" and not get_settings().openai_api_key:
        provider = "local"
    if provider == "openai":
        try:
            return _openai(video, work, language=language, progress=progress)
        except Exception as e:  # noqa: BLE001
            if not _is_quota_error(e):
                raise
            # Out of OpenAI credit: transcribe locally instead of failing the whole source.
            import logging

            logging.getLogger("clipper").warning("OpenAI has no credit left; falling back to local Whisper.")
            try:
                return _local(video, work, language=language, progress=progress), 0.0
            except Exception as le:  # noqa: BLE001
                from app.jobs.queue import BlockedError

                raise BlockedError("OpenAI account has no credit left and local Whisper is unavailable "
                                   f"({le}). Add OpenAI credit or set TRANSCRIPTION_PROVIDER=local.") from e
    return _local(video, work, language=language, progress=progress), 0.0


def _is_quota_error(e: Exception) -> bool:
    """True for OpenAI 'insufficient_quota' (no credit), which retrying never fixes."""
    text = str(e).lower()
    return getattr(e, "code", None) == "insufficient_quota" or "insufficient_quota" in text or "no credits remaining" in text


def _openai(video: Path, work: Path, *, language: str | None, progress) -> tuple[dict, float]:
    from openai import OpenAI

    client = OpenAI(api_key=get_settings().openai_api_key, max_retries=4, timeout=600)
    duration = probe(video)["duration"]
    words: list[dict] = []
    segments: list[dict] = []
    texts: list[str] = []
    detected = None
    n = max(1, int((duration + CHUNK_SECONDS - 1) // CHUNK_SECONDS))
    for i in range(n):
        start = i * CHUNK_SECONDS
        chunk = extract_audio(video, work / f"chunk{i}.mp3", sr=16000, fmt="mp3", bitrate="48k",
                              start=start, duration=min(CHUNK_SECONDS, duration - start))
        with open(chunk, "rb") as f:
            kwargs = dict(model="whisper-1", file=f, response_format="verbose_json",
                          timestamp_granularities=["word", "segment"])
            if language:
                kwargs["language"] = language
            r = client.audio.transcriptions.create(**kwargs)
        data = r.model_dump() if hasattr(r, "model_dump") else dict(r)
        detected = detected or data.get("language")
        for w in data.get("words") or []:
            words.append({"w": w["word"].strip(), "s": round(w["start"] + start, 3), "e": round(w["end"] + start, 3), "p": None})
        for s in data.get("segments") or []:
            segments.append({"id": len(segments), "s": round(s["start"] + start, 3), "e": round(s["end"] + start, 3),
                             "text": s["text"].strip(), "no_speech_prob": s.get("no_speech_prob")})
        texts.append((data.get("text") or "").strip())
        if progress:
            progress((i + 1) / n)
    words = attach_punctuation(words, segments)
    cost = duration / 60 * OPENAI_USD_PER_MIN
    return {"provider": "openai:whisper-1", "language": _lang_code(detected), "text": " ".join(texts),
            "words": words, "segments": segments}, cost


def _local(video: Path, work: Path, *, language: str | None, progress) -> dict:
    try:
        from faster_whisper import WhisperModel
    except ImportError as e:  # pragma: no cover
        raise RuntimeError("No transcription provider available: set OPENAI_API_KEY or install faster-whisper.") from e
    # Decode with FFmpeg ourselves (16 kHz mono float32) so faster-whisper never needs PyAV.
    pcm = read_pcm(video, sr=16000)
    duration = len(pcm) / 16000 or 1
    model = WhisperModel(get_settings().local_whisper_model, device="cpu", compute_type="int8")
    segs, info = model.transcribe(pcm, language=language, word_timestamps=True, vad_filter=True,
                                  beam_size=5, condition_on_previous_text=False)
    words, segments, texts = [], [], []
    for s in segs:
        segments.append({"id": len(segments), "s": round(s.start, 3), "e": round(s.end, 3), "text": s.text.strip(),
                         "no_speech_prob": s.no_speech_prob})
        texts.append(s.text.strip())
        for w in s.words or []:
            words.append({"w": w.word.strip(), "s": round(w.start, 3), "e": round(w.end, 3), "p": round(w.probability, 3)})
        if progress:
            progress(min(0.99, s.end / duration))
    return {"provider": f"local:faster-whisper-{get_settings().local_whisper_model}", "language": info.language,
            "text": " ".join(texts), "words": [w for w in words if w["w"]], "segments": segments}


def attach_punctuation(words: list[dict], segments: list[dict]) -> list[dict]:
    """whisper-1 word lists drop punctuation; restore it from the segment text where tokens align."""
    import re

    out = []
    si = 0
    for seg in segments:
        tokens = re.findall(r"\S+", seg["text"])
        seg_words = []
        while si < len(words) and words[si]["s"] < seg["e"] + 0.05:
            seg_words.append(words[si])
            si += 1
        ti = 0
        for w in seg_words:
            norm = re.sub(r"[^\w']", "", w["w"]).lower()
            while ti < len(tokens) and re.sub(r"[^\w']", "", tokens[ti]).lower() != norm and ti < len(tokens) - 1:
                if re.sub(r"[^\w']", "", tokens[ti]).lower().startswith(norm[:2] or "#"):
                    break
                ti += 1
            if ti < len(tokens) and re.sub(r"[^\w']", "", tokens[ti]).lower() == norm:
                w = {**w, "w": tokens[ti]}
                ti += 1
            out.append(w)
    out.extend(words[si:])
    return out


def _lang_code(name: str | None) -> str | None:
    if not name:
        return None
    m = {"dutch": "nl", "english": "en", "german": "de", "french": "fr", "spanish": "es"}
    return m.get(name.lower(), name[:5])


def words_in_range(words: list[dict], start: float, end: float) -> list[dict]:
    return [w for w in words if w["e"] > start and w["s"] < end]


def text_in_range(words: list[dict], start: float, end: float) -> str:
    return " ".join(w["w"] for w in words_in_range(words, start, end))
