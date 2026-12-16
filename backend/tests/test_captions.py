from datetime import date

from app.services.captions import PlatformCaption, assemble, compliance_checks
from tests.test_rulebook import full_rb


def test_assemble_puts_disclosure_first_and_adds_required():
    rb = full_rb()
    c = assemble(PlatformCaption(platform="tiktok", caption="Hij liep gewoon weg 😂", extra_hashtags=["podcast"]), rb)
    lines = c["caption"].split("\n")
    assert lines[0] == "Reclame voor Sportpoeder"
    assert "#sportpoeder" in c["caption"] and "@sportpoeder" in c["caption"] and "#podcast" in c["caption"]


def _checks(rb, caption_text, **kw):
    args = dict(rb=rb, platform="tiktok", clip={"start": 0, "end": 30}, caption={"caption": caption_text},
                render_meta={"duration": 30, "disclosure": "Reclame", "subject_visible": True},
                campaign={"start_date": date(2026, 12, 1), "end_date": date(2027, 1, 31), "joined_at": "2026-12-02"},
                source_approved=True, qc_passed=True, today=date(2026, 12, 16))
    args.update(kw)
    return {c["name"]: c for c in compliance_checks(**args)}


def test_compliance_passes_for_good_clip():
    rb = full_rb()
    cap = assemble(PlatformCaption(platform="tiktok", caption="Wat een verhaal"), rb)["caption"]
    checks = _checks(rb, cap)
    assert all(c["passed"] for c in checks.values()), [c for c in checks.values() if not c["passed"]]


def test_compliance_catches_problems():
    rb = full_rb()
    checks = _checks(rb, "no tags here", platform="youtube", today=date(2027, 3, 1),
                     campaign={"joined_at": None}, source_approved=False)
    failed = {n for n, c in checks.items() if not c["passed"]}
    assert {"platform_allowed", "approved_source", "campaign_window", "joined_campaign", "required_hashtags",
            "required_mentions", "caption_disclosure"} <= failed
