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
