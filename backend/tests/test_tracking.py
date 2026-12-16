"""Speaker tracking / reframing decisions with a scripted face detector (no model weights needed)."""

import numpy as np
import pytest

from app.services import render
from app.services.signals import Face


def fake_frames(n, fps=4.0):
    def gen(src, fps=fps, width=480, start=0.0, duration=0.0):
        for i in range(int(duration * fps)):
            yield start + i / fps, np.zeros((270, 480, 3), np.uint8)
    return gen


@pytest.fixture
def scripted(monkeypatch):
    def setup(script):
        calls = {"i": 0}

        def detect(img):
            faces = script(calls["i"])
            calls["i"] += 1
            return faces
        monkeypatch.setattr(render, "iter_frames", fake_frames(0))
        monkeypatch.setattr(render, "detect_faces", detect)
    return setup


def test_vertical_source_is_native(scripted):
    scripted(lambda i: [])
    assert render.track_subject(None, [[0, 5]], 1080, 1920)["layout"] == "native"


def test_no_faces_falls_back_to_fit(scripted):
    scripted(lambda i: [] if i % 3 else [Face(0.5, 0.4, 0.1, 0.2, 0.9)])
    out = render.track_subject(None, [[0, 10]], 1920, 1080)
    assert out["layout"] == "fit"
    assert out["face_coverage"] < 0.4


def test_single_speaker_is_steady(scripted):
    # tiny jitter must not move the camera (dead zone)
    scripted(lambda i: [Face(0.30 + (0.004 if i % 2 else -0.004), 0.4, 0.12, 0.2, 0.9)])
    out = render.track_subject(None, [[0, 10]], 1920, 1080)
    assert out["layout"] == "track"
    xs = [x for _, x in out["keyframes"]]
    assert max(xs) - min(xs) < 0.02
    assert abs(xs[0] - 0.30) < 0.02


def test_switch_between_speakers_is_a_hard_cut(scripted):
    # one person left for 5 s, then the other person right for 5 s (4 fps → 20 samples each)
    scripted(lambda i: [Face(0.2 if i < 20 else 0.8, 0.4, 0.12, 0.2, 0.9)])
    out = render.track_subject(None, [[0, 10]], 1920, 1080)
    kfs = out["keyframes"]
    assert abs(kfs[0][1] - 0.2) < 0.02
    assert abs(kfs[-1][1] - 0.8) < 0.02
    jumps = [b[1] - a[1] for a, b in zip(kfs, kfs[1:])]
    assert max(jumps) > 0.4, "speaker change should be a cut, not a slow pan"


def test_crop_expression_clamps_and_eases():
    # big jump: hard cut, clamped to [0, src_w - crop_w]
    assert render.crop_x_expr([[0.0, 0.0], [2.0, 1.0]], 1920, 608) == "if(lt(t,2.000),0,1312)"
    # small move: 0.4 s cosine ease ending at the keyframe time
    expr = render.crop_x_expr([[0.0, 0.5], [2.0, 0.55]], 1920, 608)
    assert expr.startswith("if(lt(t,1.600),656,") and "cos(PI*" in expr and expr.endswith(",752))")
