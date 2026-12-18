"""Real FFmpeg / Whisper tests on generated development media."""

import re

import pytest

from app.services import qc
from app.services import render as rnd
from app.services.media import probe
from app.services.signals import audio_signals, visual_signals
from app.services.transcribe import transcribe


from tests.conftest import LINES, local_whisper_available, reference_transcript

HAS_WHISPER = local_whisper_available()


@pytest.fixture(scope="module")
def transcript(speech_video):
    return reference_transcript(speech_video)


@pytest.mark.skipif(not HAS_WHISPER, reason="faster-whisper model weights not downloadable here (huggingface.co blocked)")
def test_local_whisper_word_timestamps(speech_video, tmp_path):
    res, cost = transcribe(speech_video, tmp_path, provider="local")
    assert cost == 0
    words = res["words"]
    assert len(words) > 60
    assert all(w["e"] >= w["s"] for w in words)
    assert all(b["s"] >= a["s"] - 0.05 for a, b in zip(words, words[1:])), "timestamps must be ordered"
    assert words[-1]["e"] <= probe(speech_video)["duration"] + 0.5
    # synthetic espeak voice + tiny model: allow some misheard words, but most must match
    norm = lambda t: re.sub(r"[^a-z0-9 ]", "", t.lower()).split()  # noqa: E731
    ref = norm(" ".join(LINES))
    assert qc.wer(ref, norm(res["text"])) < 0.3


def test_reference_transcript_sane(transcript, speech_video):
    words = transcript["words"]
    assert len(words) > 60
    assert all(w["e"] >= w["s"] for w in words)
    text = transcript["text"].lower()
    assert "teacher" in text and "homework" in text
    assert words[-1]["e"] <= probe(speech_video)["duration"] + 0.5


def test_signals(speech_video, transcript):
    a = audio_signals(speech_video, transcript["words"])
    assert any(e["type"] == "pause" for e in a["events"])
    v = visual_signals(speech_video, fps=1.0, width=320)
    assert len(v["samples"]) >= 20


def test_segments_and_mapping():
    words = [{"w": "a", "s": 0, "e": 1}, {"w": "b", "s": 3, "e": 4}, {"w": "c", "s": 4.1, "e": 5}]
    segs = rnd.build_segments(0, 5, words, [])
    assert len(segs) == 2 and rnd.output_duration(segs) < 5
    assert rnd.map_time(3.5, segs) == pytest.approx(segs[0][1] - segs[0][0] + (3.5 - segs[1][0]))
    assert rnd.map_time(2.0, segs) is None
    # never cut through laughter
    segs2 = rnd.build_segments(0, 5, words, [{"type": "laughter_like", "t": 1.5, "end": 2.5}])
    assert len(segs2) == 1


def test_crop_expression_is_valid_math():
    expr = rnd.crop_x_expr([[0, 0.3], [2.0, 0.35], [4.0, 0.8]], 1920, 606)
    assert expr.count("if(") == 2 and "cos" not in expr


def test_ass_highlight_and_safe_area():
    ass = rnd.build_ass([{"w": "Hello", "s": 0, "e": 0.4}, {"w": "world.", "s": 0.5, "e": 0.9}],
                        disclosure="Reclame", duration=1.0)
    assert "Disclosure" in ass and "\\c&H0000E5FF&" in ass
    margin_v = int(ass.split("Style: Sub,")[1].split(",")[20])
    assert margin_v >= int(1920 * rnd.SAFE["bottom"])


def test_full_render_and_tech_qc(speech_video, transcript, tmp_path):
    words = transcript["words"]
    start = next(w["s"] for w in words if w["w"].lower().startswith("so"))
    end = start + 20
    sig = {"audio": audio_signals(speech_video, words)}
    plan = rnd.default_plan(start, end, words, sig, speech_video, probe(speech_video), disclosure="Reclame")
    assert plan["layout"] == "fit"  # synthetic video has no faces
    out = tmp_path / "clip.mp4"
    res = rnd.render(speech_video, out, plan, words, tmp_path)
    info = probe(out)
    assert (info["width"], info["height"]) == (1080, 1920)
    assert info["video_codec"] == "h264" and info["audio_codec"] == "aac"
    checks = qc.tech_checks(out, min_s=10, max_s=60)
    failing = [c for c in checks if not c.passed and c.severity == "blocking"]
    assert not failing, failing
    sub_checks = qc.subtitle_checks(res["words_out"], res["duration"], None)
    assert all(c.passed for c in sub_checks), sub_checks
    if HAS_WHISPER:  # independent re-transcription matches the burned subtitles
        re_res, _ = transcribe(out, tmp_path, provider="local")
        acc = qc.subtitle_checks(res["words_out"], res["duration"], re_res["words"])
        assert all(c.passed for c in acc), acc
    assert len(rnd.perceptual_hash(out)) == 64
