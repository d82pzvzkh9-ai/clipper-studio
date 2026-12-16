"""Non-AI signals extracted from audio and video.

These do not decide what is funny; they give Claude concrete evidence
(pauses, energy bursts, laughter-like bursts, scene cuts, faces, motion) to reason with,
and give the renderer face positions for reframing.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np

from app.config import get_settings
from app.services.media import iter_frames, read_pcm

# ----------------------------------------------------------------------------- audio

WIN = 0.25  # seconds


def audio_signals(src: Path, words: list[dict] | None = None) -> dict:
    sr = 16000
    pcm = read_pcm(src, sr)
    hop = int(sr * WIN)
    n = len(pcm) // hop
    if n == 0:
        return {"window": WIN, "rms_db": [], "events": []}
    frames = pcm[: n * hop].reshape(n, hop)
    rms = np.sqrt(np.mean(frames**2, axis=1) + 1e-10)
    db = 20 * np.log10(rms + 1e-10)
    zcr = np.mean(np.abs(np.diff(np.sign(frames), axis=1)), axis=1) / 2
    speech_floor = np.percentile(db, 30)
    loud = np.percentile(db, 90)

    events: list[dict] = []
    # Energy bursts: windows well above the speaker's typical loudness (shouting, reactions, laughter)
    z = (db - db.mean()) / (db.std() + 1e-6)
    i = 0
    while i < n:
        if z[i] > 1.8:
            j = i
            while j + 1 < n and z[j + 1] > 1.2:
                j += 1
            seg_zcr = float(zcr[i : j + 1].mean())
            dur = (j - i + 1) * WIN
            kind = "energy_burst"
            # laughter-like: repeated short loud pulses with noisy spectrum
            if dur >= 0.75 and seg_zcr > np.percentile(zcr, 70) and _pulsing(db[i : j + 1]):
                kind = "laughter_like"
            events.append({"t": round(i * WIN, 2), "end": round((j + 1) * WIN, 2), "type": kind,
                           "peak_db": round(float(db[i : j + 1].max()), 1)})
            i = j + 1
        else:
            i += 1

    # Pauses: from word timings if available (more precise), else from energy
    pauses = []
    if words:
        for a, b in zip(words, words[1:]):
            gap = b["s"] - a["e"]
            if gap >= 0.7:
                pauses.append({"t": round(a["e"], 2), "end": round(b["s"], 2), "type": "pause", "dur": round(gap, 2)})
    else:
        quiet = db < speech_floor - 6
        i = 0
        while i < n:
            if quiet[i]:
                j = i
                while j + 1 < n and quiet[j + 1]:
                    j += 1
                if (j - i + 1) * WIN >= 0.75:
                    pauses.append({"t": round(i * WIN, 2), "end": round((j + 1) * WIN, 2), "type": "pause",
                                   "dur": round((j - i + 1) * WIN, 2)})
                i = j + 1
            else:
                i += 1
    events.extend(pauses)
    events.sort(key=lambda e: e["t"])
    # downsample loudness curve to 1 value/second for storage
    per_sec = db[: (n // 4) * 4].reshape(-1, 4).mean(axis=1) if n >= 4 else db
    return {"window": 1.0, "rms_db": [round(float(x), 1) for x in per_sec], "speech_floor_db": round(float(speech_floor), 1),
            "loud_db": round(float(loud), 1), "events": events}


def _pulsing(seg_db: np.ndarray) -> bool:
    if len(seg_db) < 3:
        return False
    d = np.diff(seg_db)
    sign_changes = np.sum(np.diff(np.sign(d)) != 0)
    return sign_changes >= len(seg_db) * 0.4


# ----------------------------------------------------------------------------- video

_detector = None


@dataclass
class Face:
    x: float  # centre, normalised 0..1
    y: float
    w: float  # width, normalised
    h: float
    score: float


def _get_detector():
    global _detector
    if _detector is None:
        model = getattr(get_settings(), "face_model_path", None)
        if model and Path(model).exists():
            _detector = ("yunet", cv2.FaceDetectorYN.create(str(model), "", (320, 320), 0.7))
        else:
            casc = cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_frontalface_default.xml")
            prof = cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_profileface.xml")
            _detector = ("haar", (casc, prof))
    return _detector


def detect_faces(img: np.ndarray) -> list[Face]:
    h, w = img.shape[:2]
    kind, det = _get_detector()
    faces: list[Face] = []
    if kind == "yunet":
        det.setInputSize((w, h))
        _, res = det.detect(img)
        for r in res if res is not None else []:
            x, y, fw, fh = r[:4]
            faces.append(Face((x + fw / 2) / w, (y + fh / 2) / h, fw / w, fh / h, float(r[-1])))
    else:
        gray = cv2.equalizeHist(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY))
        min_size = (max(24, w // 20), max(24, w // 20))
        front, prof = det
        rects = list(front.detectMultiScale(gray, 1.1, 6, minSize=min_size))
        if not rects:
            rects = list(prof.detectMultiScale(gray, 1.1, 6, minSize=min_size))
        for x, y, fw, fh in rects:
            faces.append(Face((x + fw / 2) / w, (y + fh / 2) / h, fw / w, fh / h, 1.0))
    faces.sort(key=lambda f: -f.w)
    return faces[:4]


def visual_signals(src: Path, *, fps: float = 1.0, start: float = 0, duration: float | None = None,
                   width: int = 320, progress=None, total: float | None = None) -> dict:
    """Scene cuts, motion energy and faces sampled at `fps`."""
    samples = []
    cuts = []
    prev_hist = None
    prev_small = None
    for t, img in iter_frames(src, fps=fps, width=width, start=start, duration=duration):
        hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
        hist = cv2.calcHist([hsv], [0, 1], None, [32, 32], [0, 180, 0, 256])
        cv2.normalize(hist, hist)
        small = cv2.resize(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY), (64, 36)).astype(np.int16)
        motion = float(np.abs(small - prev_small).mean()) if prev_small is not None else 0.0
        if prev_hist is not None:
            d = cv2.compareHist(prev_hist, hist, cv2.HISTCMP_BHATTACHARYYA)
            if d > 0.45:
                cuts.append(round(t, 2))
        prev_hist, prev_small = hist, small
        faces = detect_faces(img)
        samples.append({"t": round(t, 2), "motion": round(motion, 2),
                        "faces": [[round(f.x, 3), round(f.y, 3), round(f.w, 3), round(f.h, 3)] for f in faces]})
        if progress and total:
            progress(min(0.99, (t - start) / total))
    return {"fps": fps, "samples": samples, "scene_cuts": cuts}


def summarize_window(signals: dict, start: float, end: float) -> dict:
    """Compact description of signals inside [start, end] for prompts."""
    audio = signals.get("audio", {})
    video = signals.get("video", {})
    ev = [e for e in audio.get("events", []) if start <= e["t"] <= end]
    samples = [s for s in video.get("samples", []) if start <= s["t"] <= end]
    cuts = [c for c in video.get("scene_cuts", []) if start <= c <= end]
    faces = [len(s["faces"]) for s in samples]
    return {
        "laughter_like": [e["t"] for e in ev if e["type"] == "laughter_like"],
        "energy_bursts": [e["t"] for e in ev if e["type"] == "energy_burst"],
        "pauses": [(e["t"], e.get("dur")) for e in ev if e["type"] == "pause"],
        "scene_cuts": cuts,
        "avg_faces": round(sum(faces) / len(faces), 2) if faces else 0,
        "max_motion": max((s["motion"] for s in samples), default=0),
    }
