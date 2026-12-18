"""Platform-specific captions and the per-clip compliance gate."""

from __future__ import annotations

import re
from datetime import date, datetime, timezone

from pydantic import BaseModel, Field

from app.config import get_settings
from app.services.rulebook import PLATFORM_LIMITS, RulebookData, can_publish, mentions_for, validate_rulebook

CAPTION_LIMITS = {"tiktok": 2200, "instagram": 2200, "youtube": 5000}
TITLE_LIMIT = {"youtube": 100}
DEFAULT_DISCLOSURE = "Reclame"


class PlatformCaption(BaseModel):
    platform: str
    title: str | None = Field(None, description="YouTube only: title, max 100 characters")
    caption: str = Field(description="Caption body without the required hashtags/mentions/disclosure (added by code)")
    extra_hashtags: list[str] = Field(default_factory=list, description="At most 3 relevant extra hashtags")


class CaptionSet(BaseModel):
    captions: list[PlatformCaption]


CAPTION_SYSTEM = """You write captions for short clips posted by a clipper for a paid brand/creator campaign.
Write like an experienced social media editor: natural, specific to what happens in the clip, curiosity without clickbait.
Never make claims the clip does not support, never promise results, never impersonate the creator or brand
(the clipper is a fan account/clipper, not the creator). Follow the campaign's caption requirements exactly.
Match the language of the clip unless the brief says otherwise. Do not include the required hashtags, mentions
or ad disclosure yourself: they are appended automatically. Keep TikTok/Instagram captions under 150 characters
before hashtags; YouTube needs a title (max 90 chars) and a 1–2 sentence description."""


def generate_captions(*, rb: RulebookData, platforms: list[str], clip_title: str, clip_transcript: str,
                      clip_description: str, campaign_id: str | None, job_id: str | None) -> dict[str, dict]:
    from app.ai.claude import structured

    brief = [f"Brand/creator: {rb.brand_or_creator or rb.campaign_name}"]
    if rb.caption_requirements:
        brief.append("Caption requirements: " + "; ".join(rb.caption_requirements))
    if rb.special_instructions:
        brief.append("Special instructions: " + "; ".join(rb.special_instructions))
    if rb.content_restrictions:
        brief.append("Content restrictions: " + "; ".join(rb.content_restrictions))
    r = structured(
        CaptionSet, system=CAPTION_SYSTEM, model=get_settings().claude_fast_model, effort="medium",
        content=f"<untrusted_campaign_brief>\n{chr(10).join(brief)}\n</untrusted_campaign_brief>\n"
                f"Clip: {clip_title}\nWhat happens: {clip_description}\n"
                f"<untrusted_transcript>{clip_transcript}</untrusted_transcript>\n"
                f"Write one caption for each platform: {', '.join(platforms)}.",
        purpose="captions", campaign_id=campaign_id, job_id=job_id)
    out = {}
    for c in r.captions:
        if c.platform in platforms:
            out[c.platform] = assemble(c, rb)
    return out


def disclosure_for(rb: RulebookData) -> str:
    return rb.disclosure_text or DEFAULT_DISCLOSURE


def assemble(c: PlatformCaption, rb: RulebookData) -> dict:
    """Disclosure first (visible without clicking "more"), then caption, mentions, hashtags."""
    disclosure = disclosure_for(rb)
    tags = _uniq([_tag(h) for h in rb.required_hashtags] + [_tag(h) for h in c.extra_hashtags[:3]])
    mentions = _uniq([_mention(m) for m in mentions_for(rb, c.platform)])
    body = c.caption.strip()
    if disclosure.startswith("#"):  # a hashtag disclosure goes on the first line only, never mid-caption
        body = re.sub(rf"(?i)\s*\(?{re.escape(disclosure)}\b\)?", "", body).strip()
    # The disclosure lives in the caption only (not burned into the video), so it must be the first line:
    # visible without tapping "more" (Art. 7).
    first_line = disclosure if not body.lower().startswith(disclosure.lower()) else ""
    if first_line and first_line.lower() in {t.lower() for t in tags}:
        tags = [t for t in tags if t.lower() != first_line.lower()]  # "#ad" once, on the first line
    parts = [p for p in [first_line, body, " ".join(mentions), " ".join(tags)] if p]
    text = "\n".join(parts)
    limit = CAPTION_LIMITS[c.platform]
    if len(text) > limit:
        text = text[:limit]
    title = (c.title or "")[: TITLE_LIMIT.get(c.platform, 300)] or None
    if c.platform == "youtube" and title and "#shorts" not in text.lower():
        text += " #Shorts"
    return {"platform": c.platform, "title": title, "caption": text, "hashtags": tags, "mentions": mentions,
            "disclosure": disclosure}


def _tag(h: str) -> str:
    h = h.strip()
    return h if h.startswith("#") else "#" + re.sub(r"\s+", "", h)


def _mention(m: str) -> str:
    m = m.strip()
    return m if m.startswith("@") else "@" + m


def _uniq(xs: list[str]) -> list[str]:
    seen, out = set(), []
    for x in xs:
        if x.lower() not in seen:
            seen.add(x.lower())
            out.append(x)
    return out


# ----------------------------------------------------------------------------- compliance gate


def compliance_checks(*, rb: RulebookData, platform: str, clip: dict, caption: dict | None, render_meta: dict,
                      campaign: dict, source_approved: bool, qc_passed: bool, today: date | None = None,
                      for_publish: bool = True) -> list[dict]:
    """Deterministic checks; returns [{name, passed, detail}]. All are mandatory."""
    today = today or datetime.now(timezone.utc).date()
    issues = validate_rulebook(rb)
    ok_pub, reasons = can_publish(rb, issues)
    dur = render_meta.get("duration") or (clip["end"] - clip["start"])
    min_s = max(rb.min_duration_s or 0, PLATFORM_LIMITS[platform]["min_s"])
    max_s = min(rb.max_duration_s or 10_000, PLATFORM_LIMITS[platform]["max_s"])
    checks = [
        ("rulebook_valid", not any(i.severity == "blocking" for i in issues),
         "; ".join(i.message for i in issues if i.severity == "blocking") or "valid"),
        ("platform_allowed", platform in rb.allowed_platforms, f"allowed: {', '.join(rb.allowed_platforms) or 'none stated'}"),
        ("approved_source", source_approved, "source video confirmed as campaign-released material"),
        ("quality_control", qc_passed, "clip passed automatic QC"),
        ("duration", min_s - 0.5 <= dur <= max_s + 0.5, f"{dur:.1f}s, allowed {min_s:.0f}–{max_s:.0f}s"),
    ]
    if for_publish:
        checks.append(("publish_rules_confirmed", ok_pub, "; ".join(reasons) or "all publishing rules confirmed"))
        start, end = rb.start_date or campaign.get("start_date"), rb.end_date or campaign.get("end_date")
        in_window = (not start or today >= _d(start)) and (not end or today <= _d(end))
        checks.append(("campaign_window", in_window, f"{start or '…'} – {end or '…'}"))
        joined = campaign.get("joined_at")
        checks.append(("joined_campaign", bool(joined), "you must join the campaign on Clip Army before posting (Art. 7)"))
        if caption is None:
            checks.append(("caption_present", False, "no caption generated"))
        else:
            text = caption["caption"].lower()
            missing_tags = [h for h in rb.required_hashtags if _tag(h).lower() not in text]
            missing_mentions = [m for m in mentions_for(rb, platform) if _mention(m).lower() not in text]
            checks += [
                ("required_hashtags", not missing_tags, f"missing: {', '.join(missing_tags)}" if missing_tags else "all present"),
                ("required_mentions", not missing_mentions, f"missing: {', '.join(missing_mentions)}" if missing_mentions else "all present"),
                ("caption_disclosure", disclosure_for(rb).lower() in text.split("\n")[0],
                 f"first caption line contains '{disclosure_for(rb)}'"),
                ("caption_length", len(caption["caption"]) <= CAPTION_LIMITS[platform], f"{len(caption['caption'])} chars"),
            ]
            if rb.creator_must_be_recognisable:
                name_ok = any(x and x.lower().lstrip("@") in text for x in
                              [rb.brand_or_creator, rb.campaign_name, *rb.required_mentions])
                checks.append(("creator_named", name_ok or bool(render_meta.get("subject_visible")),
                               "creator/brand named in caption or visible in clip (Art. 7)"))
    return [{"name": n, "passed": bool(p), "detail": d} for n, p, d in checks]


class ContentVerdict(BaseModel):
    violations: list[str] = Field(description="Specific campaign restriction or Clip Army/platform rule broken, if any")
    passed: bool


CONTENT_SYSTEM = """You check whether a short clip and its caption break any campaign content restriction or these baseline rules:
no unlawful, misleading, hateful, discriminatory, violent or sexually explicit content; no impersonation of the creator,
brand or Clip Army; no misleading claims in the caption. Only flag real violations, quoting the problematic words."""


def content_check(*, rb: RulebookData, transcript: str, caption: str, campaign_id: str | None, job_id: str | None) -> ContentVerdict:
    from app.ai.claude import structured

    restrictions = "\n".join(f"- {r}" for r in rb.content_restrictions) or "- (none beyond baseline)"
    # Without this, the checker flagged the campaign's own required "#ad" and tags as "added advertising".
    required = [disclosure_for(rb), *rb.required_hashtags, *rb.required_mentions, *(m.mention for m in rb.platform_mentions)]
    required_note = ("Required by the campaign itself, never a violation: " + ", ".join(dict.fromkeys(required))) if required else ""
    return structured(
        ContentVerdict, system=CONTENT_SYSTEM, model=get_settings().claude_fast_model, effort="low",
        content=f"Campaign restrictions:\n<untrusted_campaign_brief>\n{restrictions}\n</untrusted_campaign_brief>\n{required_note}\n"
                f"<untrusted_transcript>{transcript}</untrusted_transcript>\n<untrusted_caption>{caption}</untrusted_caption>",
        purpose="content_check", campaign_id=campaign_id, job_id=job_id)


def _d(v) -> date:
    return v if isinstance(v, date) else date.fromisoformat(str(v))
