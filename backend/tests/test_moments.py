import json

from app.services import moments as mom


WORDS = [{"w": w, "s": i * 0.5, "e": i * 0.5 + 0.4} for i, w in enumerate(
    "Hello there. This is a story about a cat. It was funny. The end.".split())]


def test_utterances_split_on_sentence_and_gap():
    us = mom.utterances(WORDS + [{"w": "Later", "s": 20, "e": 20.4}])
    assert us[-1]["text"] == "Later"
    assert all(u["e"] >= u["s"] for u in us)


def test_snap_boundaries_respects_words_and_duration():
    s, e = mom.snap_boundaries(0.7, 3.1, WORDS, {}, min_s=2, max_s=4, duration=100)
    assert s <= 0.7 and e - s <= 4.01 and e - s >= 2
    # a laugh right after the end extends the clip a bit
    sig = {"audio": {"events": [{"t": 3.6, "end": 4.6, "type": "laughter_like"}]}}
    _, e2 = mom.snap_boundaries(0.7, 3.1, WORDS, sig, min_s=2, max_s=10, duration=100)
    assert e2 > e


def test_dedupe_marks_overlaps():
    items = [
        {"id": "a", "start": 0, "end": 30, "transcript": "the cat story is great", "overall": 8, "source_video_id": "v", "title": "A", "status": "candidate"},
        {"id": "b", "start": 5, "end": 32, "transcript": "something else", "overall": 7, "source_video_id": "v", "title": "B", "status": "candidate"},
        {"id": "c", "start": 100, "end": 130, "transcript": "the cat story is great", "overall": 6, "source_video_id": "w", "title": "C", "status": "candidate"},
        {"id": "d", "start": 200, "end": 230, "transcript": "totally different words here", "overall": 6.5, "source_video_id": "v", "title": "D", "status": "candidate"},
    ]
    out = {i["id"]: i["status"] for i in mom.dedupe(items)}
    assert out == {"a": "candidate", "b": "duplicate", "c": "duplicate", "d": "candidate"}


def test_overall_and_duration_range():
    scores = {k: 8 for k in mom.SCORE_KEYS}
    assert mom.overall_score(scores) == 8
    assert mom.duration_range({}, ["tiktok", "youtube"]) == (15.0, 60.0)
    assert mom.duration_range({"max_duration_s": 240}, ["instagram"]) == (15.0, 180.0)


def test_humor_and_emotion_only_count_when_they_help():
    # Sober, useful podcast moment: not funny, but a strong hook and clear.
    sober = {"hook": 7, "humor": 1, "retention": 7, "entertainment": 6, "unexpectedness": 7, "context_clarity": 8,
             "visual_interest": 5, "emotional_impact": 4, "campaign_suitability": 8}
    assert mom.overall_score(sober) >= mom.MIN_OVERALL
    funny = {**sober, "humor": 9}
    assert mom.overall_score(funny) > mom.overall_score(sober)


def test_subtitle_corrections_handle_words_and_phrases():
    from app.jobs.handlers import corrected_words

    words = [{"w": w, "s": i, "e": i + 0.5} for i, w in enumerate(["Je", "hebt", "achter", "je", "slaap", "nodig,", "p's."])]
    out = corrected_words(words, {"achter je slaap": "acht uur slaap", "p's": "pees"})
    assert [w["w"] for w in out] == ["Je", "hebt", "acht uur slaap", "nodig,", "pees."]
    assert out[2]["s"] == 2 and out[2]["e"] == 4.5


def test_qc_fix_schema_has_no_free_form_dict():
    # Structured outputs need fixed keys; a dict[str, str] field always came back empty.
    from app.services.qc import Fixes, apply_fixes

    schema = json.dumps(Fixes.model_json_schema())
    assert '"additionalProperties": {"type": "string"}' not in schema
    f = Fixes(subtitle_corrections=[{"wrong": "treint", "correct": "traint"}])
    _, _, plan = apply_fixes({}, f, clip_start=10, clip_end=40, words=[], source_duration=100)
    assert plan["subtitle_corrections"] == {"treint": "traint"}


def test_subtitle_correction_does_not_double_punctuation():
    from app.jobs.handlers import corrected_words

    words = [{"w": "zou", "s": 0, "e": 0.3}, {"w": "nemen?", "s": 0.3, "e": 0.6}]
    assert corrected_words(words, {"zou nemen": "zout nemen?"})[0]["w"] == "zout nemen?"


def test_hook_title_and_overlay():
    from app.jobs.handlers import hook_title
    from app.services.render import build_ass

    assert hook_title('"Volledig rusten bij een blessure? Nee."') == "Volledig rusten bij een blessure? Nee."
    assert hook_title("x" * 120) is None and hook_title("") is None
    words = [{"w": "Rust", "s": 0.2, "e": 0.5}, {"w": "is", "s": 0.5, "e": 0.7}]
    ass = build_ass(words, disclosure="#ad", duration=30, hook_text="Rust is géén herstel")
    hook_lines = [line for line in ass.splitlines() if ",Hook," in line and line.startswith("Dialogue")]
    assert len(hook_lines) == 1 and "0:00:03.00" in hook_lines[0] and "Rust is géén herstel" in hook_lines[0]
    assert ",Hook," not in build_ass(words, disclosure="#ad", duration=30).split("[Events]")[1]


def test_subtitle_correction_keys_with_punctuation_inside():
    from app.jobs.handlers import corrected_words

    words = [{"w": w, "s": i, "e": i + 0.5} for i, w in enumerate(["Oh", "kut", "haar,", "wees", "vandaag"])]
    out = corrected_words(words, {"kut haar, wees": "kut, HRV is"})
    assert [w["w"] for w in out] == ["Oh", "kut, HRV is", "vandaag"]


def test_subtitle_groups_never_overlap():
    import re

    from app.services.render import build_ass

    words = [{"w": w, "s": i * 0.3, "e": i * 0.3 + 0.6} for i, w in enumerate("een pees herstelt het beste als die onder zware belasting herstelt".split())]
    ass = build_ass(words, disclosure=None, duration=10)
    t = lambda x: sum(float(p) * m for p, m in zip(x.split(":"), (3600, 60, 1)))  # noqa: E731
    events = sorted((t(a), t(b)) for a, b in re.findall(r"Dialogue: 0,([^,]+),([^,]+),Sub", ass))
    assert all(events[i][1] <= events[i + 1][0] + 1e-6 for i in range(len(events) - 1))


def test_reviewer_cannot_reword_what_was_said():
    from app.services import qc

    review = qc.AIReview(makes_sense=True, complete_story=True, strong_opening=True, natural_ending=True,
                         correct_person_visible=True, visually_professional=True, meaning_preserved=True,
                         subtitles_ok=False, campaign_ok=True, original_edit=True, problems=[], verdict="",
                         fixes=qc.Fixes(subtitle_corrections=[{"wrong": "gezeik", "correct": "gedoe"}]))
    checks = qc.review_checks(review)
    heard = [{"w": w, "s": 0, "e": 0} for w in "kan er weer gezeik optreden".split()]
    qc.drop_unsupported_corrections(review, checks, heard)
    assert review.fixes.subtitle_corrections == []
    assert qc.passed(checks)


def test_reviewer_subtitle_guess_does_not_fail_a_clip_with_low_measured_wer():
    from app.services import qc

    review = qc.AIReview(makes_sense=True, complete_story=True, strong_opening=True, natural_ending=True,
                         correct_person_visible=True, visually_professional=True, meaning_preserved=True,
                         subtitles_ok=False, campaign_ok=True, original_edit=True, problems=[], verdict="",
                         fixes=qc.Fixes(subtitle_corrections=[{"wrong": "ten minste", "correct": "tenminste"}]))
    checks = [qc.Check(name="subtitle_accuracy", passed=True, detail="WER 2% vs independent re-transcription")]
    checks += qc.review_checks(review)
    qc.drop_unsupported_corrections(review, checks, [{"w": "tenminste", "s": 0, "e": 0}])
    assert qc.passed(checks)
