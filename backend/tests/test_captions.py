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


def test_platform_specific_mentions_and_single_ad():
    # Live test (Sportpoeder): @tussendeset only on TikTok, @sportpoeder.podcast only on Instagram/YouTube,
    # and "#ad" appeared twice (disclosure line + hashtag).
    from app.services.captions import PlatformCaption, assemble, compliance_checks
    from app.services.rulebook import PlatformMention, RulebookData

    rb = RulebookData(campaign_name="Sportpoeder Podcast", required_hashtags=["#ad"], disclosure_text="#ad",
                      allowed_platforms=["tiktok", "instagram"],
                      platform_mentions=[PlatformMention(platform="tiktok", mention="@tussendeset"),
                                         PlatformMention(platform="instagram", mention="@sportpoeder.podcast")])
    tt = assemble(PlatformCaption(platform="tiktok", caption="Rust is geen herstel"), rb)
    ig = assemble(PlatformCaption(platform="instagram", caption="Rust is geen herstel"), rb)
    assert "@tussendeset" in tt["caption"] and "@sportpoeder.podcast" not in tt["caption"]
    assert "@sportpoeder.podcast" in ig["caption"] and "@tussendeset" not in ig["caption"]
    assert tt["caption"].lower().count("#ad") == 1
    checks = {c["name"]: c for c in compliance_checks(rb=rb, platform="tiktok", clip={"start": 0, "end": 30},
                                                      caption=tt, render_meta={"duration": 30, "disclosure": "#ad"},
                                                      campaign={}, source_approved=True, qc_passed=True)}
    assert checks["required_hashtags"]["passed"] and checks["required_mentions"]["passed"]


def test_disclosure_is_first_caption_line_not_in_video(monkeypatch):
    # WG: "#ad" belongs in the caption, not burned into the video.
    from app.config import get_settings
    from app.services.render import build_ass
    from app.services.rulebook import RulebookData

    assert get_settings().burn_in_disclosure is False
    rb = RulebookData(campaign_name="Sportpoeder", required_hashtags=["#ad"], disclosure_text="#ad",
                      allowed_platforms=["tiktok"])
    c = assemble(PlatformCaption(platform="tiktok", caption="Rust is geen herstel #ad"), rb)
    assert c["caption"].split("\n")[0] == "#ad"
    checks = {x["name"]: x for x in compliance_checks(rb=rb, platform="tiktok", clip={"start": 0, "end": 30},
                                                      caption=c, render_meta={"duration": 30, "disclosure": None},
                                                      campaign={}, source_approved=True, qc_passed=True)}
    assert "disclosure_burned_in" not in checks and checks["caption_disclosure"]["passed"]
    late = compliance_checks(rb=rb, platform="tiktok", clip={"start": 0, "end": 30},
                             caption={"caption": "Rust is geen herstel\n#ad"}, render_meta={"duration": 30},
                             campaign={}, source_approved=True, qc_passed=True)
    assert not next(x for x in late if x["name"] == "caption_disclosure")["passed"]
    ass = build_ass([{"w": "Rust", "s": 0.0, "e": 0.5}], disclosure=None, duration=5)
    assert "#ad" not in ass.split("[Events]")[1]


def test_hashtag_disclosure_moved_out_of_body():
    # Live run: "... Spotify. #ad Sportpoeder" put the disclosure mid-caption (hidden behind "more").
    from app.services.rulebook import RulebookData

    rb = RulebookData(campaign_name="Sportpoeder", required_hashtags=["#ad"], disclosure_text="#ad",
                      allowed_platforms=["tiktok"])
    c = assemble(PlatformCaption(platform="tiktok", caption="Rust is geen herstel. #ad Sportpoeder"), rb)
    assert c["caption"].split("\n")[0] == "#ad" and c["caption"].lower().count("#ad") == 1
    assert "Rust is geen herstel. Sportpoeder" in c["caption"]
