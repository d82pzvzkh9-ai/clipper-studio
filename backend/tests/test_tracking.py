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
        monkeypatch.setattr(render, "shot_cuts", lambda src, s, d: [c for c in cuts if s < c < s + d])
    cuts: list[float] = []
    setup.cuts = cuts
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


def test_crop_expression_only_holds_and_jumps():
    # hard cut, clamped to [0, src_w - crop_w], switched a hair before the keyframe
    assert render.crop_x_expr([[0.0, 0.0], [2.0, 1.0]], 1920, 608) == "if(lt(t,1.9950),0,1312)"
    # small moves are jumps too: never an eased pan (a pan across a camera cut looks like a stutter)
    expr = render.crop_x_expr([[0.0, 0.5], [2.0, 0.55]], 1920, 608)
    assert expr == "if(lt(t,1.9950),656,752)"


def test_camera_cut_moves_the_crop_exactly_at_the_cut(scripted):
    # shot A: face at 0.30 until 2.4 s; camera cut; shot B: face at 0.42 (a "small" move that used to be eased)
    scripted.cuts.append(2.4)
    scripted(lambda i: [Face(0.30 if i < 10 else 0.42, 0.4, 0.12, 0.2, 0.9)])
    kfs = render.track_subject(None, [[0, 6]], 1920, 1080)["keyframes"]
    assert [round(t, 2) for t, _ in kfs] == [0.0, 2.4]
    assert abs(kfs[0][1] - 0.30) < 0.02 and abs(kfs[1][1] - 0.42) < 0.02


def test_no_movement_inside_a_shot(scripted):
    # a subject that drifts slowly inside one shot keeps one steady framing
    scripted(lambda i: [Face(0.40 + i * 0.002, 0.4, 0.12, 0.2, 0.9)])
    kfs = render.track_subject(None, [[0, 10]], 1920, 1080)["keyframes"]
    assert len(kfs) == 1


def test_segment_join_is_a_shot_boundary(scripted):
    # two kept pieces of the source: the crop may only change at the join (output 3.0 s)
    scripted(lambda i: [Face(0.25 if i < 12 else 0.45, 0.4, 0.12, 0.2, 0.9)])
    kfs = render.track_subject(None, [[0, 3], [10, 13]], 1920, 1080)["keyframes"]
    assert [round(t, 2) for t, _ in kfs] == [0.0, 3.0]


def test_snap_moves_crop_change_onto_the_cut_frame():
    kfs = render.snap_to_cuts([[0.0, 0.3], [2.66, 0.5], [8.0, 0.4]], [2.64, 5.0])
    assert kfs == [[0.0, 0.3], [2.64, 0.5], [8.0, 0.4]]


def test_auto_zooms_are_hard_punch_ins_on_phrase_starts():
    from app.services.render import auto_zooms, group_words, zoom_filter
    words = [{"w": f"w{i}{',' if i % 4 == 3 else ''}", "s": i * 0.5, "e": i * 0.5 + 0.4} for i in range(50)]
    zs = auto_zooms(words, 25.0)
    assert zs and zs[0][0] >= 3.0
    starts = {g[0]["s"] for g in group_words(words)}
    assert all(a in starts for a, _ in zs)
    assert all(b - a >= 1.5 for a, b in zs)
    assert all(zs[i + 1][0] - zs[i][1] >= 3.0 for i in range(len(zs) - 1))
    f = zoom_filter(zs, "in", "out")
    assert "overlay=0:0:enable=" in f and "zoompan" not in f
