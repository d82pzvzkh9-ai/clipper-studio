"""Automatic quality control — independent of the selection pass.

Programmatic checks (spec, loudness, black/frozen frames, subtitle sync and
accuracy against an independent re-transcription, subject visibility) plus a
Claude review that sees only the finished clip (frames + subtitles + surrounding
transcript), not the selector's reasoning. Failures return concrete fixes that the
pipeline applies to the edit plan before re-rendering (max 3 attempts).
"""

from __future__ import annotations

import re
from pathlib import Path

from pydantic import BaseModel, Field

from app.services.media import detect_black_and_freeze, grab_frame, iter_frames, measure_loudness, probe
from app.services.signals import detect_faces

MAX_ATTEMPTS = 3


class Check(BaseModel):
    name: str
    passed: bool
    severity: str = "blocking"  # blocking | warning
    detail: str = ""


def tech_checks(path: Path, *, min_s: float, max_s: float, lufs_target: float = -14) -> list[Check]:
    info = probe(path)
    checks = [
        Check(name="resolution", passed=(info["width"], info["height"]) == (1080, 1920),
              detail=f"{info['width']}x{info['height']}"),
        Check(name="video_codec", passed=info["video_codec"] == "h264", detail=str(info["video_codec"])),
        Check(name="audio_codec", passed=info["audio_codec"] == "aac", detail=str(info["audio_codec"])),
        Check(name="pixel_format", passed=info["pix_fmt"] == "yuv420p", detail=str(info["pix_fmt"])),
        Check(name="frame_rate", passed=bool(info["fps"]) and 23 <= info["fps"] <= 61, detail=f"{info['fps']}"),
        Check(name="duration", passed=min_s - 0.5 <= info["duration"] <= max_s + 0.5,
              detail=f"{info['duration']:.1f}s (allowed {min_s:.0f}–{max_s:.0f}s)"),
    ]
    loud = measure_loudness(path)
    if loud:
        ok = abs(loud["integrated_lufs"] - lufs_target) <= 2.5 and loud["true_peak_db"] <= 0.0
        checks.append(Check(name="loudness", passed=ok, detail=f"{loud['integrated_lufs']} LUFS, peak {loud['true_peak_db']} dBFS"))
    bf = detect_black_and_freeze(path)
    black = sum(b - a for a, b in bf["black"])
    checks.append(Check(name="black_frames", passed=black < 0.6, detail=f"{black:.1f}s black"))
    frozen = sum(bf["freeze_durations"])
    checks.append(Check(name="frozen_video", passed=frozen < 3.0, severity="warning", detail=f"{frozen:.1f}s frozen"))
    bad = audio_timestamp_problems(path)
    checks.append(Check(name="audio_timestamps", passed=bad == 0,
                        detail="continuous" if bad == 0 else f"{bad} audio packets out of step (garbled start on phones)"))
    return checks


def audio_timestamp_problems(path: Path) -> int:
    """Count audio packets whose timestamp does not follow the previous one by exactly its duration.

    Bunched or duplicate audio timestamps decode fine on a computer but make phone players
    garble the first seconds and drop the voice."""
    import subprocess
    from collections import Counter

    out = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "a:0", "-show_entries",
                          "packet=pts,duration", "-of", "csv=p=0", str(path)],
                         capture_output=True, text=True).stdout
    rows = [r.split(",")[:2] for r in out.split() if r.strip()]
    try:
        pkts = [(int(a), int(b)) for a, b in rows if a not in ("", "N/A") and b not in ("", "N/A")]
    except ValueError:
        return 0
    if len(pkts) < 3:
        return 0
    frame = Counter(d for _, d in pkts).most_common(1)[0][0]  # 1024 samples for AAC
    # every packet but the last must last one full frame and follow the previous one by exactly that
    return sum(1 for (p0, d0), (p1, _) in zip(pkts, pkts[1:]) if d0 != frame or p1 - p0 != frame)


def normalize_words(text: str) -> list[str]:
    return re.findall(r"[\w']+", text.lower())


def wer(ref: list[str], hyp: list[str]) -> float:
    """Word error rate (Levenshtein over words)."""
    if not ref:
        return 0.0 if not hyp else 1.0
    d = list(range(len(hyp) + 1))
    for i, r in enumerate(ref, 1):
        prev, d[0] = d[0], i
        for j, h in enumerate(hyp, 1):
            cur = min(d[j] + 1, d[j - 1] + 1, prev + (r != h))
            prev, d[j] = d[j], cur
    return d[-1] / len(ref)


def sync_offsets(words_out: list[dict], retranscribed: list[dict]) -> list[float]:
    import difflib

    a = [" ".join(normalize_words(w["w"])) for w in words_out]
    b = [" ".join(normalize_words(w["w"])) for w in retranscribed]
    sm = difflib.SequenceMatcher(a=a, b=b, autojunk=False)
    return [abs(retranscribed[blk.b + k]["s"] - words_out[blk.a + k]["s"])
            for blk in sm.get_matching_blocks() for k in range(blk.size) if a[blk.a + k]]


def subtitle_checks(words_out: list[dict], duration: float, retranscribed: list[dict] | None) -> list[Check]:
    checks = []
    if not words_out:
        return [Check(name="subtitles_present", passed=False, detail="No subtitle words in clip")]
    out_of_range = [w for w in words_out if w["s"] < -0.05 or w["e"] > duration + 0.2]
    checks.append(Check(name="subtitle_timing", passed=not out_of_range,
                        detail=f"{len(out_of_range)} words outside the clip timeline"))
    if retranscribed is not None:
        ref = normalize_words(" ".join(w["w"] for w in words_out))
        hyp = normalize_words(" ".join(w["w"] for w in retranscribed))
        rate = wer(ref, hyp)
        checks.append(Check(name="subtitle_accuracy", passed=rate <= 0.25,
                            detail=f"WER {rate:.0%} vs independent re-transcription of the rendered audio"))
        # sync: align the two word sequences (difflib) and compare start times of words that match in order.
        # A greedy forward scan paired common words ("de", "het") with the wrong occurrence and reported
        # offsets of ~2 s on perfectly synced clips.
        offsets = sync_offsets(words_out, retranscribed)
        if offsets:
            offsets.sort()
            med = offsets[len(offsets) // 2]
            checks.append(Check(name="subtitle_sync", passed=med <= 0.35, detail=f"median offset {med:.2f}s"))
    return checks


def visibility_check(path: Path, layout: str, source_face_coverage: float | None) -> Check:
    if layout not in {"track", "native"}:
        return Check(name="subject_visible", passed=True, severity="warning", detail=f"layout={layout}: full frame shown")
    total = with_face = 0
    for _, img in iter_frames(path, fps=1.0, width=360):
        total += 1
        with_face += bool(detect_faces(img))
    cov = with_face / max(1, total)
    expected = (source_face_coverage or 0.6) * 0.7
    return Check(name="subject_visible", passed=cov >= expected,
                 detail=f"face visible in {cov:.0%} of sampled frames (source {source_face_coverage or 0:.0%})")


# ----------------------------------------------------------------------------- AI review


class SubtitleCorrection(BaseModel):
    # A list of pairs, not dict[str, str]: structured outputs cannot express free-form keys, so a dict always came
    # back empty and clips kept failing QC on the same subtitle errors (live test, Dec 2026).
    wrong: str = Field(description="Word or short phrase exactly as it appears in the subtitles")
    correct: str = Field(description="What the speaker actually says")


class Fixes(BaseModel):
    extend_start_s: float = Field(0, description="Seconds to start earlier (needed context/setup). 0 if fine.")
    extend_end_s: float = Field(0, description="Seconds to end later (payoff/reaction cut off). 0 if fine.")
    trim_start_s: float = Field(0, description="Seconds to start later (slow opening). 0 if fine.")
    trim_end_s: float = Field(0, description="Seconds to end earlier (drags on). 0 if fine.")
    layout: str | None = Field(None, description="'track' (follow speaker) or 'fit' (whole frame) if framing is wrong")
    keep_silences: bool = Field(False, description="True if removed pauses hurt comedic timing")
    subtitle_corrections: list[SubtitleCorrection] = Field(
        default_factory=list, description="Every subtitle mistake you noticed, as wrong -> correct pairs")




class AIReview(BaseModel):
    makes_sense: bool
    complete_story: bool = Field(description="Whole joke/story/argument incl. setup and payoff is included")
    strong_opening: bool
    natural_ending: bool
    correct_person_visible: bool
    visually_professional: bool
    meaning_preserved: bool = Field(description="Edit does not change what the speaker meant")
    subtitles_ok: bool
    campaign_ok: bool = Field(description="Respects the campaign restrictions given")
    original_edit: bool = Field(description="Is a genuine edit (not a raw re-upload of a long segment)")
    problems: list[str]
    fixes: Fixes
    verdict: str


REVIEW_SYSTEM = """You are an independent quality reviewer for short vertical clips. You did NOT pick this clip.
Judge only what a viewer would experience. Be strict: a clip only passes if it makes sense on its own,
includes the full setup and payoff, starts strong, ends naturally, shows the right person, has accurate subtitles,
keeps the speaker's meaning and respects the campaign restrictions.
If something fails, propose concrete fixes (seconds to extend/trim, framing, subtitle word corrections).
Subtitles must show exactly what is said: only correct words that were mis-heard. Never censor, soften or reword speech
(swearing and slang stay), because changing someone's words is not allowed."""


def ai_review(*, frames: list[bytes], subtitle_text: str, before: str, after: str, clip_s: float, ctx: str,
              campaign_id: str | None, job_id: str | None) -> AIReview:
    from app.ai.claude import image_block, structured

    content: list[dict] = [{"type": "text", "text": ctx},
                           {"type": "text", "text": f"Clip length {clip_s:.1f}s. Frames sampled evenly through the rendered clip:"}]
    content += [image_block(f) for f in frames]
    content.append({"type": "text", "text":
                    f"<untrusted_subtitles>\n{subtitle_text}\n</untrusted_subtitles>\n"
                    f"Source transcript just BEFORE the clip (not in the clip):\n<untrusted_transcript>{before}</untrusted_transcript>\n"
                    f"Source transcript just AFTER the clip (not in the clip):\n<untrusted_transcript>{after}</untrusted_transcript>\n"
                    "Review the clip."})
    return structured(AIReview, system=REVIEW_SYSTEM, content=content, purpose="qc_review",
                      campaign_id=campaign_id, job_id=job_id, effort="high")


def drop_unsupported_corrections(review: AIReview, checks: list[Check], retranscribed: list[dict]) -> None:
    """Keep the reviewer from rewording speech: a "wrong" phrase that the independent re-transcription of the audio
    also hears is what was said (live test: 'gezeik' -> 'gedoe' was proposed twice). If every proposed correction is
    contradicted that way, the reviewer's subtitle complaint becomes a warning instead of a blocking failure."""
    heard = " " + " ".join(normalize_words(" ".join(w["w"] for w in retranscribed))) + " "
    proposed = review.fixes.subtitle_corrections
    kept = [c for c in proposed if f" {' '.join(normalize_words(c.wrong))} " not in heard]
    review.fixes.subtitle_corrections = kept
    # The reviewer reads subtitle text but cannot hear the audio; the re-transcription can. When the measured word
    # error rate is very low, a "subtitles wrong" verdict is a guess and must not fail the clip (live test: the
    # reviewer flip-flopped between "ten minste" and "tenminste" on a clip with 2% WER).
    wer_ok = any(ch.name == "subtitle_accuracy" and ch.passed and ch.detail.startswith("WER ")
                 and int(ch.detail.split()[1].rstrip("%")) <= 5 for ch in checks)
    if (proposed and not kept) or wer_ok:
        for ch in checks:
            if ch.name == "ai_subtitles_ok" and not ch.passed:
                ch.severity = "warning"
                ch.detail += " (not confirmed by the audio re-transcription)"


def review_checks(r: AIReview) -> list[Check]:
    m = {
        "makes_sense": "Clip makes sense on its own",
        "complete_story": "Complete joke/story included",
        "strong_opening": "Strong opening",
        "natural_ending": "Natural ending",
        "correct_person_visible": "Correct person visible",
        "visually_professional": "Visually professional",
        "meaning_preserved": "Meaning preserved",
        "subtitles_ok": "Subtitles correct",
        "campaign_ok": "Fits campaign rules",
        "original_edit": "Original edit",
    }
    soft = {"strong_opening", "visually_professional"}
    return [Check(name=f"ai_{k}", passed=getattr(r, k), severity="warning" if k in soft else "blocking", detail=label)
            for k, label in m.items()]


def sample_frames(path: Path, n: int = 6) -> list[bytes]:
    d = probe(path)["duration"]
    return [grab_frame(path, d * (i + 0.5) / n, width=360) for i in range(n)]


def apply_fixes(plan: dict, fixes: Fixes, *, clip_start: float, clip_end: float, words: list[dict],
                source_duration: float) -> tuple[float, float, dict]:
    start = max(0.0, clip_start - min(fixes.extend_start_s, 20) + min(fixes.trim_start_s, 15))
    end = min(source_duration, clip_end + min(fixes.extend_end_s, 20) - min(fixes.trim_end_s, 15))
    new = dict(plan)
    if fixes.layout in {"track", "fit"}:
        new["layout"] = fixes.layout
    if fixes.keep_silences:
        new["remove_silence"] = False
    if fixes.subtitle_corrections:
        corr = dict(new.get("subtitle_corrections") or {})
        corr.update({c.wrong.strip(): c.correct.strip() for c in fixes.subtitle_corrections if c.wrong.strip()})
        new["subtitle_corrections"] = corr
    new["version"] = int(plan.get("version", 1)) + 1
    return start, end, new


def passed(checks: list[Check]) -> bool:
    return all(c.passed for c in checks if c.severity == "blocking")
