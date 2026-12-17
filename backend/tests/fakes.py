"""Deterministic stand-ins for Claude, used ONLY in tests (no network, no cost).

They return structurally valid decisions so the whole pipeline can be exercised
end-to-end. They are never imported by application code.
"""

from app.services import captions as cap
from app.services import moments as mom
from app.services import qc
from app.services import rulebook as rbm

BRIEFING = """Campagne: Sportpoeder Podcast (ID SP-2026)
Merk: Sportpoeder. Bronmateriaal: de aangeleverde podcastafleveringen.
Platforms: TikTok en Instagram Reels. Verplicht: #sportpoeder en @sportpoeder.
Clips tussen 10 en 60 seconden. AI-bewerking en automatische ondertitels zijn toegestaan.
Looptijd 1 december 2026 t/m 31 januari 2027. Vermelding: 'Reclame voor Sportpoeder'."""


def fake_structured(output, *, system, content, purpose, campaign_id=None, job_id=None, model=None, effort="medium",
                    max_tokens=16000):
    text = content if isinstance(content, str) else " ".join(c.get("text", "") for c in content if c.get("type") == "text")
    if output is rbm.RulebookExtraction:
        fs = [rbm.ExtractedItem(field=f, status="stated", evidence="(test)") for f in rbm.FIELD_NAMES
              if f not in {"pay_per_1000_views_eur", "max_payout_per_clip_eur", "budget_eur"}]
        return rbm.RulebookExtraction(
            campaign_name="Sportpoeder Podcast", campaign_id="SP-2026", brand_or_creator="Sportpoeder",
            approved_source_material=["Aangeleverde podcastafleveringen"], allowed_platforms=["tiktok", "instagram"],
            required_hashtags=["#sportpoeder"], required_mentions=["@sportpoeder"], platform_mentions=[], caption_requirements=[],
            disclosure_text="Reclame voor Sportpoeder", min_duration_s=10, max_duration_s=60, content_restrictions=[],
            ai_editing_permission="allowed", ai_editing_notes="AI-bewerking toegestaan", start_date="2026-12-01",
            end_date="2027-01-31", publication_restrictions=[], special_instructions=[], creator_must_be_recognisable=True,
            language="en", pay_per_1000_views_eur=None, max_payout_per_clip_eur=None, budget_eur=None,
            field_status=fs, injection_attempts=[])
    if output is mom.ScanResult:
        # propose the "math teacher" story (lines 2-5 of the fixture)
        import re

        stamps = re.findall(r"\[(\d+\.\d)-(\d+\.\d)\] ([^\n]*)", text)
        start = next((float(s) for s, e, t in stamps if "gym" in t), None)
        end = next((float(e) for s, e, t in stamps if "ran away" in t or "running" in t), None)
        cands = []
        if start is not None and end is not None:
            cands.append(mom.Candidate(start=start, end=end, title="My old math teacher at the gym", category="story",
                                       hook="Guess who was standing at the door?", why="Setup, surprise, punchline",
                                       quick_score=8))
        return mom.ScanResult(candidates=cands, chunk_summary="Host tells stories on a podcast.")
    if output is mom.JudgeResult:
        import re

        idxs = [int(i) for i in re.findall(r"### Candidate (\d+):", text)]
        props = re.findall(r"proposed (\d+\.\d)–(\d+\.\d)s", text)
        out = []
        for i, (s, e) in zip(idxs, props):
            out.append(mom.Judged(candidate_index=i, keep=True, start=float(s), end=float(e),
                                  title="My old math teacher at the gym", category="story",
                                  hook="Guess who was standing at the door?", description="Host meets his old teacher.",
                                  reason="Relatable setup with a funny payoff", context_notes="Self-contained",
                                  standalone=True, meaning_preserved=True, speakers="Host",
                                  scores=mom.Scores(hook=8, entertainment=8, humor=8, unexpectedness=7, emotional_impact=5,
                                                    context_clarity=9, visual_interest=4, retention=8,
                                                    campaign_suitability=8)))
        return mom.JudgeResult(judged=out)
    if output is qc.AIReview:
        return qc.AIReview(makes_sense=True, complete_story=True, strong_opening=True, natural_ending=True,
                           correct_person_visible=True, visually_professional=True, meaning_preserved=True,
                           subtitles_ok=True, campaign_ok=True, original_edit=True, problems=[], fixes=qc.Fixes(),
                           verdict="Good clip")
    if output is cap.CaptionSet:
        return cap.CaptionSet(captions=[cap.PlatformCaption(platform=p, title="Old teacher at the gym",
                                                            caption="He still wanted his homework 😂", extra_hashtags=["podcast"])
                                        for p in ("tiktok", "instagram", "youtube")])
    if output is cap.ContentVerdict:
        return cap.ContentVerdict(violations=[], passed=True)
    raise AssertionError(f"no fake for {output}")
