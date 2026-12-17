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
