"""Intelligent moment detection and viral scoring.

Two passes, like an experienced clipper:
1. **Scan** (fast model): read the whole transcript in overlapping chunks, annotated
   with audio/visual evidence, and propose candidate moments.
2. **Judge** (strong model): for the strongest candidates, look at a wider context
   window and real video frames, fix the boundaries so the clip starts on a hook and
   ends on the payoff, and score 9 dimensions.

Then deterministic code snaps boundaries to word timings, enforces duration rules,
removes near-duplicates and ranks.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

from app.config import get_settings
from app.growth.hooks import prompt_block as hook_prompt_block
from app.services.signals import summarize_window

SCORE_KEYS = ["hook", "entertainment", "humor", "unexpectedness", "emotional_impact", "context_clarity",
              "visual_interest", "retention", "campaign_suitability"]
DEFAULT_WEIGHTS = {"hook": 1.5, "entertainment": 1.3, "humor": 0.9, "unexpectedness": 1.0, "emotional_impact": 0.9,
                   "context_clarity": 1.3, "visual_interest": 0.6, "retention": 1.4, "campaign_suitability": 1.2}
CATEGORIES = ["funny_conversation", "unexpected_statement", "reaction", "awkward", "argument", "hot_take",
              "revelation", "emotional", "story", "punchline", "unexpected_ending", "insight", "other"]
Category = Literal["funny_conversation", "unexpected_statement", "reaction", "awkward", "argument", "hot_take",
                   "revelation", "emotional", "story", "punchline", "unexpected_ending", "insight", "other"]

MIN_OVERALL = 6.5
CHUNK_S = 360.0
OVERLAP_S = 45.0


# ----------------------------------------------------------------------------- transcript formatting


def utterances(words: list[dict], max_len: float = 12.0, gap: float = 0.6) -> list[dict]:
    """Group words into readable timestamped lines."""
    out: list[dict] = []
    cur: list[dict] = []
    for w in words:
        if cur and (w["s"] - cur[-1]["e"] >= gap or w["e"] - cur[0]["s"] > max_len
                    or (re.search(r"[.!?]$", cur[-1]["w"]) and w["e"] - cur[0]["s"] > 4)):
            out.append({"s": cur[0]["s"], "e": cur[-1]["e"], "text": " ".join(x["w"] for x in cur)})
            cur = []
        cur.append(w)
    if cur:
        out.append({"s": cur[0]["s"], "e": cur[-1]["e"], "text": " ".join(x["w"] for x in cur)})
    return out


def annotated_transcript(words: list[dict], signals: dict, start: float, end: float) -> str:
    audio_ev = [e for e in signals.get("audio", {}).get("events", []) if start <= e["t"] <= end]
    cuts = [c for c in signals.get("video", {}).get("scene_cuts", []) if start <= c <= end]
    samples = {int(s["t"]): len(s["faces"]) for s in signals.get("video", {}).get("samples", [])}
    lines = []
    for u in utterances([w for w in words if start <= w["s"] < end]):
        marks = []
        for e in audio_ev:
            if u["s"] - 0.5 <= e["t"] <= u["e"] + 1.5:
                if e["type"] == "laughter_like":
                    marks.append(f"laughter-like@{e['t']:.1f}")
                elif e["type"] == "energy_burst":
                    marks.append(f"loud@{e['t']:.1f}")
                elif e["type"] == "pause" and e.get("dur", 0) >= 1.0:
                    marks.append(f"pause {e['dur']:.1f}s@{e['t']:.1f}")
        if any(u["s"] <= c <= u["e"] + 0.5 for c in cuts):
            marks.append("scene-cut")
        f = samples.get(int(u["s"]))
        if f is not None:
            marks.append(f"faces:{f}")
        lines.append(f"[{u['s']:.1f}-{u['e']:.1f}] {u['text']}" + (f"  ⟨{', '.join(marks)}⟩" if marks else ""))
    return "\n".join(lines)


# ----------------------------------------------------------------------------- AI schemas


class Candidate(BaseModel):
    start: float
    end: float
    title: str
    category: Category
    hook: str = Field(description="The first line/moment that grabs attention")
    why: str = Field(description="Why this is entertaining, specifically")
    quick_score: float = Field(description="1-10 first impression of viral potential")


class ScanResult(BaseModel):
    candidates: list[Candidate]
    chunk_summary: str = Field(description="2-3 sentences: who is talking and about what in this part")


class Scores(BaseModel):
    hook: int = Field(ge=1, le=10)
    entertainment: int = Field(ge=1, le=10)
    humor: int = Field(ge=1, le=10)
    unexpectedness: int = Field(ge=1, le=10)
    emotional_impact: int = Field(ge=1, le=10)
    context_clarity: int = Field(ge=1, le=10)
    visual_interest: int = Field(ge=1, le=10)
    retention: int = Field(ge=1, le=10)
    campaign_suitability: int = Field(ge=1, le=10)


class Judged(BaseModel):
    candidate_index: int
    keep: bool
    start: float
    end: float
    title: str
    category: Category
    hook: str = Field(description="Hook for the first 3 seconds as short on-screen text (max 60 characters, in the "
                      "clip's language), faithful to what is said: no claims or promises the clip does not make")
    description: str
    reason: str = Field(description="Why a viewer would stop scrolling and watch to the end")
    context_notes: str = Field(description="Context needed / risks of misrepresenting what was said")
    standalone: bool = Field(description="Makes sense without watching the original")
    meaning_preserved: bool = Field(description="Cutting here does not change the meaning of what was said")
    speakers: str = Field(description="Who speaks and who reacts, as far as can be told")
    hook_type: str = Field("other", description="Hook library ID that dominates the first 3 seconds")
    scores: Scores
    reject_reason: str | None = None


class JudgeResult(BaseModel):
    judged: list[Judged]


SCAN_SYSTEM = """You are a senior short-form video clipper. You find the moments in long videos that make people stop scrolling.
You read a timestamped transcript annotated with evidence from the audio and video
(laughter-like bursts, loud reactions, pauses, scene cuts, number of visible faces).

Look for: funny conversations, unexpected statements, unusual or awkward reactions, arguments, bold but acceptable opinions,
surprising revelations, emotional moments, strong stories, punchlines, unexpected endings.
Understand WHY something is entertaining (setup → payoff, tension, contrast, status reversal, relatability),
not just where it is loud. A laugh only matters if there is something to laugh about.

Each candidate must:
- start at or just before the hook (no slow warm-up), but include the setup needed to understand it;
- end right after the payoff/reaction, never mid-sentence;
- respect the requested duration range;
- not take a statement out of context in a way that changes its meaning.
Prefer fewer, stronger candidates. Return an empty list if nothing in this part is worth clipping."""

JUDGE_SYSTEM = """You are the head editor of a clipping team. Quality beats quantity: five exceptional clips beat twenty mediocre ones.
For each candidate you get a wider transcript window, evidence signals and frames from the video.
Decide whether to keep it, fix its start/end (seconds, inside the given window) so it opens on a hook and lands the payoff,
and score each dimension 1-10 honestly (most moments are 4-6; reserve 9-10 for exceptional):
hook (first 2 seconds), entertainment, humor (1 if not meant to be funny), unexpectedness, emotional_impact,
context_clarity (understandable with zero context), visual_interest (what is on screen), retention (would people watch to the end),
campaign_suitability (fits the campaign brief and restrictions).
Reject candidates that need missing context, misrepresent the speaker, break the campaign restrictions,
or are weak. Never extend a clip to include unrelated material.

""" + hook_prompt_block()


def campaign_context(rulebook: dict, insights: str | None, min_s: float, max_s: float,
                     growth_hint: str | None = None) -> str:
    parts = [
        f"Campaign: {rulebook.get('campaign_name') or '?'} — brand/creator: {rulebook.get('brand_or_creator') or '?'}",
        f"Clip duration: {min_s:.0f}–{max_s:.0f} seconds.",
    ]
    if rulebook.get("content_restrictions"):
        parts.append("Content restrictions: " + "; ".join(rulebook["content_restrictions"]))
    if rulebook.get("special_instructions"):
        parts.append("Special instructions: " + "; ".join(rulebook["special_instructions"]))
    if rulebook.get("language"):
        parts.append(f"Language: {rulebook['language']}")
    if insights:
        parts.append("What performed well before (use as a soft prior, not a rule): " + insights)
    if growth_hint:
        parts.append("Measured on our own accounts (soft prior, never a reason to misrepresent a moment): " + growth_hint)
    required = [rulebook.get("disclosure_text") or "Reclame", *(rulebook.get("required_hashtags") or []),
                *(rulebook.get("required_mentions") or []), *(m["mention"] for m in rulebook.get("platform_mentions") or [])]
    # Trusted, outside the untrusted block: a reviewer once asked to remove the campaign's own mandatory "#ad" label.
    note = ("Required by the campaign and added by Clipper Studio on purpose, never a problem: the "
            "caption tags " + ", ".join(dict.fromkeys(required)) + ". Opinions and advice spoken by the people in the "
            "source video are the creator's own content, not claims added by the clipper.")
    return "<untrusted_campaign_brief>\n" + "\n".join(parts) + "\n</untrusted_campaign_brief>\n" + note


def scan(words: list[dict], signals: dict, duration: float, ctx: str, *, campaign_id: str | None, job_id: str | None,
         progress=None) -> tuple[list[Candidate], list[str]]:
    from app.ai.claude import structured

    cands: list[Candidate] = []
    summaries: list[str] = []
    starts = []
    t = 0.0
    while t < duration:
        starts.append(t)
        t += CHUNK_S - OVERLAP_S
    for i, s in enumerate(starts):
        e = min(duration, s + CHUNK_S)
        text = annotated_transcript(words, signals, s, e)
        if len(text) < 80:
            continue
        r = structured(
            ScanResult,
            system=SCAN_SYSTEM,
            content=f"{ctx}\n\nPart {i + 1}/{len(starts)} ({s:.0f}s–{e:.0f}s of {duration:.0f}s).\n"
                    f"<untrusted_transcript>\n{text}\n</untrusted_transcript>\n\nPropose candidate moments.",
            purpose="moment_scan",
            campaign_id=campaign_id,
            job_id=job_id,
            model=get_settings().claude_fast_model,
            effort="medium",
        )
        summaries.append(r.chunk_summary)
        for c in r.candidates:
            if c.end > c.start and c.start >= s - 5 and c.end <= e + 5:
                cands.append(c)
        if progress:
            progress((i + 1) / len(starts))
    return merge_overlapping(cands), summaries


def merge_overlapping(cands: list[Candidate]) -> list[Candidate]:
    """Candidates from overlapping chunks that cover the same moment: keep the better one."""
    cands = sorted(cands, key=lambda c: -c.quick_score)
    kept: list[Candidate] = []
    for c in cands:
        if all(iou(c.start, c.end, k.start, k.end) < 0.5 for k in kept):
            kept.append(c)
    return sorted(kept, key=lambda c: c.start)


def iou(a0: float, a1: float, b0: float, b1: float) -> float:
    inter = max(0.0, min(a1, b1) - max(a0, b0))
    union = max(a1, b1) - min(a0, b0)
    return inter / union if union > 0 else 0.0


def judge(cands: list[Candidate], words: list[dict], signals: dict, video: Path, duration: float, ctx: str, *,
          campaign_id: str | None, job_id: str | None, batch: int = 5, progress=None) -> list[Judged]:
    from app.ai.claude import image_block, structured
    from app.services.media import grab_frame

    results: list[Judged] = []
    for bi in range(0, len(cands), batch):
        group = cands[bi : bi + batch]
        content: list[dict] = [{"type": "text", "text": ctx}]
        for j, c in enumerate(group):
            idx = bi + j
            w0, w1 = max(0.0, c.start - 40), min(duration, c.end + 25)
            sig = summarize_window(signals, c.start, c.end)
            content.append({"type": "text", "text":
                            f"\n### Candidate {idx}: \"{c.title}\" ({c.category}) proposed {c.start:.1f}–{c.end:.1f}s; "
                            f"allowed window {w0:.1f}–{w1:.1f}s\nScanner's reason: {c.why}\nSignals: {sig}\n"
                            f"<untrusted_transcript>\n{annotated_transcript(words, signals, w0, w1)}\n</untrusted_transcript>\n"
                            f"Frames at start, middle, end:"})
            for t in (c.start + 0.5, (c.start + c.end) / 2, max(c.start, c.end - 0.5)):
                try:
                    content.append(image_block(grab_frame(video, t, width=384)))
                except Exception:
                    pass
        content.append({"type": "text", "text": "\nJudge every candidate above (use its candidate_index)."})
        r = structured(JudgeResult, system=JUDGE_SYSTEM, content=content, purpose="moment_judge",
                       campaign_id=campaign_id, job_id=job_id, effort="high")
        for jd in r.judged:
            if bi <= jd.candidate_index < bi + len(group):
                results.append(jd)
        if progress:
            progress(min(1.0, (bi + batch) / max(1, len(cands))))
    return results


# ----------------------------------------------------------------------------- deterministic post-processing


# A strong moment does not have to be funny or emotional (sober explanation, a sharp tip): these only count
# when they lift the score. Without this, every educational podcast moment scored ~1 on humor and fell
# below the quality bar (live test, Sportpoeder podcast: 0 of 9 moments selected).
BONUS_ONLY = ("humor", "emotional_impact")


def overall_score(scores: dict, weights: dict | None = None) -> float:
    w = {**DEFAULT_WEIGHTS, **(weights or {})}
    base_keys = [k for k in SCORE_KEYS if k not in BONUS_ONLY]
    base = sum(scores.get(k, 0) * w[k] for k in base_keys) / sum(w[k] for k in base_keys)
    keys = base_keys + [k for k in BONUS_ONLY if scores.get(k, 0) > base]
    return round(sum(scores.get(k, 0) * w[k] for k in keys) / sum(w[k] for k in keys), 2)


def snap_boundaries(start: float, end: float, words: list[dict], signals: dict, min_s: float, max_s: float,
                    duration: float) -> tuple[float, float]:
    """Align to word edges, include a trailing laugh/reaction, enforce duration."""
    inside = [w for w in words if w["e"] > start - 0.3 and w["s"] < end + 0.3]
    if inside:
        start = max(0.0, inside[0]["s"] - 0.12)
        end = inside[-1]["e"] + 0.3
    # let a reaction right after the payoff play out (max 2.5 s)
    for e in signals.get("audio", {}).get("events", []):
        if e["type"] in {"laughter_like", "energy_burst"} and end - 0.3 <= e["t"] <= end + 1.5:
            end = max(end, min(e["end"] + 0.3, end + 2.5))
    end = min(end, duration)
    if end - start > max_s:
        # trim from the end on a word boundary
        limit = start + max_s
        ws = [w for w in words if start <= w["s"] and w["e"] <= limit]
        end = (ws[-1]["e"] + 0.2) if ws else limit
    if end - start < min_s:
        pad = min_s - (end - start)
        end = min(duration, end + pad)
        if end - start < min_s:
            start = max(0.0, end - min_s)
    return round(start, 3), round(end, 3)


def text_similarity(a: str, b: str) -> float:
    sa = set(re.findall(r"\w+", a.lower()))
    sb = set(re.findall(r"\w+", b.lower()))
    if not sa or not sb:
        return 0.0
    return len(sa & sb) / len(sa | sb)


def dedupe(items: list[dict]) -> list[dict]:
    """items: dicts with start, end, transcript, overall, source_video_id. Marks duplicates."""
    items = sorted(items, key=lambda m: -m["overall"])
    kept: list[dict] = []
    for m in items:
        dup_of = None
        for k in kept:
            same_src = k["source_video_id"] == m["source_video_id"]
            if (same_src and iou(m["start"], m["end"], k["start"], k["end"]) > 0.3) or \
               text_similarity(m["transcript"], k["transcript"]) > 0.6:
                dup_of = k
                break
        if dup_of:
            m["status"] = "duplicate"
            m["status_reason"] = f"Near-duplicate of a stronger moment ({dup_of['title']})"
        else:
            kept.append(m)
    return items


def duration_range(rulebook: dict, platforms: list[str]) -> tuple[float, float]:
    from app.services.rulebook import PLATFORM_LIMITS

    min_s = rulebook.get("min_duration_s") or 15.0
    max_s = rulebook.get("max_duration_s") or 60.0
    for p in platforms or []:
        lim = PLATFORM_LIMITS.get(p)
        if lim:
            max_s = min(max_s, lim["max_s"])
            min_s = max(min_s, lim["min_s"])
    return float(min_s), float(max(min_s + 1, max_s))
