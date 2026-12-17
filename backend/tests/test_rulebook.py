from datetime import date

from app.services.rulebook import (RuleField, RulebookData, RulebookExtraction, can_publish, extraction_to_rulebook,
                                   rulebook_status, validate_rulebook)


def full_rb(**kw) -> RulebookData:
    base = dict(campaign_name="Sportpoeder Podcast", brand_or_creator="Sportpoeder",
                approved_source_material=["Podcast afleveringen 1-3"], allowed_platforms=["tiktok", "instagram"],
                required_hashtags=["#sportpoeder"], required_mentions=["@sportpoeder"], ai_editing_permission="allowed",
                max_duration_s=60, min_duration_s=10, start_date=date(2026, 12, 1), end_date=date(2027, 1, 31),
                disclosure_text="Reclame voor Sportpoeder")
    base.update(kw)
    rb = RulebookData(**base)
    rb.fields = {k: RuleField(status="stated") for k in base}
    return rb


def test_complete_rulebook_is_valid_and_publishable():
    rb = full_rb()
    issues = validate_rulebook(rb)
    assert rulebook_status(issues) == "valid"
    assert can_publish(rb, issues)[0]


def test_missing_platforms_blocks():
    rb = full_rb(allowed_platforms=[])
    assert rulebook_status(validate_rulebook(rb)) == "blocked"


def test_unknown_ai_permission_blocks_publishing_only():
    rb = full_rb(ai_editing_permission="unknown")
    issues = validate_rulebook(rb)
    assert rulebook_status(issues) == "valid"
    ok, reasons = can_publish(rb, issues)
    assert not ok and any("AI" in r for r in reasons)


def test_forbidden_ai_blocks_everything():
    assert rulebook_status(validate_rulebook(full_rb(ai_editing_permission="forbidden"))) == "blocked"


def test_contradictory_field_blocks():
    rb = full_rb()
    rb.fields["max_duration_s"] = RuleField(status="contradictory", note="30s vs 60s")
    assert rulebook_status(validate_rulebook(rb)) == "blocked"


def test_hashtags_not_stated_blocks_publishing():
    rb = full_rb(required_hashtags=[])
    rb.fields["required_hashtags"] = RuleField(status="not_stated")
    ok, _ = can_publish(rb, validate_rulebook(rb))
    assert not ok


def test_extraction_conversion_never_invents():
    x = RulebookExtraction(
        campaign_name="X", campaign_id=None, brand_or_creator=None, approved_source_material=[], allowed_platforms=["tiktok"],
        required_hashtags=[], required_mentions=[], platform_mentions=[], caption_requirements=[], disclosure_text=None, min_duration_s=None,
        max_duration_s=None, content_restrictions=[], ai_editing_permission="unknown", ai_editing_notes=None,
        start_date="2026-13-45", end_date=None, publication_restrictions=[], special_instructions=[],
        creator_must_be_recognisable=True, language="nl", pay_per_1000_views_eur=2.0, max_payout_per_clip_eur=None,
        budget_eur=None, field_status=[], injection_attempts=[])
    rb = extraction_to_rulebook(x)
    assert rb.start_date is None  # invalid date dropped, not guessed
    assert rb.fields["required_hashtags"].status == "not_stated"
    assert rb.fields["allowed_platforms"].status == "stated"
    assert rulebook_status(validate_rulebook(rb)) == "blocked"  # no approved source material


def test_unclear_ai_permission_blocks_publishing_only():
    # Live test: "only AI voices/images are forbidden" came back as unclear and stopped all processing.
    rb = full_rb(ai_editing_permission="unknown")
    rb.fields["ai_editing_permission"] = RuleField(status="unclear", note="only AI voices/images mentioned")
    issues = validate_rulebook(rb)
    assert rulebook_status(issues) == "valid"
    assert not can_publish(rb, issues)[0]


def test_unclear_start_date_is_only_a_warning():
    rb = full_rb()
    rb.fields["start_date"] = RuleField(status="unclear", note="year inferred")
    issues = validate_rulebook(rb)
    assert rulebook_status(issues) == "valid"
    assert any(i.field == "start_date" and i.severity == "warning" for i in issues)


def test_unclear_duration_still_blocks():
    rb = full_rb()
    rb.fields["max_duration_s"] = RuleField(status="unclear", note="?")
    assert rulebook_status(validate_rulebook(rb)) == "blocked"
