"""FFmpeg / ffprobe helpers shared by ingest, analysis, rendering and QC."""

from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path

import numpy as np


class MediaError(RuntimeError):
    pass


def run(cmd: list[str], timeout: int = 3600) -> subprocess.CompletedProcess:
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    if p.returncode != 0:
        tail = (p.stderr or "")[-1500:]
        raise MediaError(f"{Path(cmd[0]).name} failed ({p.returncode}): {tail}")
    return p


def probe(path: Path) -> dict:
    p = run(["ffprobe", "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(path)], timeout=120)
    info = json.loads(p.stdout)
    v = next((s for s in info.get("streams", []) if s.get("codec_type") == "video"), None)
    a = next((s for s in info.get("streams", []) if s.get("codec_type") == "audio"), None)
    fps = None
    if v and v.get("avg_frame_rate") and v["avg_frame_rate"] != "0/0":
        n, d = v["avg_frame_rate"].split("/")
        fps = float(n) / float(d) if float(d) else None
    width, height = (v.get("width"), v.get("height")) if v else (None, None)
    rotation = 0
    if v:
        for sd in v.get("side_data_list", []) or []:
            if "rotation" in sd:
                rotation = int(sd["rotation"])
        rotation = int((v.get("tags") or {}).get("rotate", rotation))
    if abs(rotation) in (90, 270) and width and height:
        width, height = height, width
    return {
        "duration": float(info.get("format", {}).get("duration") or (v or {}).get("duration") or 0),
        "width": width,
        "height": height,
        "fps": fps,
        "video_codec": v.get("codec_name") if v else None,
        "audio_codec": a.get("codec_name") if a else None,
        "has_audio": a is not None,
        "has_video": v is not None,
        "pix_fmt": v.get("pix_fmt") if v else None,
        "bit_rate": int(info.get("format", {}).get("bit_rate") or 0),
        "audio_sample_rate": int(a.get("sample_rate")) if a and a.get("sample_rate") else None,
        "rotation": rotation,
    }


def extract_audio(src: Path, dest: Path, *, sr: int = 16000, fmt: str = "wav", bitrate: str = "48k",
                  start: float | None = None, duration: float | None = None) -> Path:
    cmd = ["ffmpeg", "-y", "-v", "error"]
    if start is not None:
        cmd += ["-ss", f"{start:.3f}"]
    cmd += ["-i", str(src)]
    if duration is not None:
        cmd += ["-t", f"{duration:.3f}"]
    cmd += ["-vn", "-ac", "1", "-ar", str(sr)]
    if fmt == "mp3":
        cmd += ["-c:a", "libmp3lame", "-b:a", bitrate]
    else:
        cmd += ["-c:a", "pcm_s16le"]
    cmd.append(str(dest))
    run(cmd)
    return dest


def read_pcm(src: Path, sr: int = 16000) -> np.ndarray:
    """Decode mono float32 PCM (used for audio signal analysis)."""
    p = subprocess.run(["ffmpeg", "-v", "error", "-i", str(src), "-vn", "-ac", "1", "-ar", str(sr), "-f", "s16le", "-"],
                       capture_output=True, timeout=3600)
    if p.returncode != 0:
        raise MediaError(p.stderr.decode(errors="ignore")[-800:])
    return np.frombuffer(p.stdout, dtype=np.int16).astype(np.float32) / 32768.0


def grab_frame(src: Path, t: float, *, width: int = 640) -> bytes:
    """Return a JPEG of the frame at time t (fast seek)."""
    p = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{max(0, t):.3f}", "-i", str(src), "-frames:v", "1",
                        "-vf", f"scale={width}:-2", "-q:v", "4", "-f", "image2", "-c:v", "mjpeg", "-"],
                       capture_output=True, timeout=120)
    if p.returncode != 0 or not p.stdout:
        raise MediaError(f"frame grab failed at {t:.2f}s")
    return p.stdout


def iter_frames(src: Path, *, fps: float, width: int, start: float = 0, duration: float | None = None):
    """Yield (t, BGR ndarray) frames sampled at `fps`, decoded at reduced width."""
    info = probe(src)
    w0, h0 = info["width"], info["height"]
    if not w0 or not h0:
        return
    height = int(round(h0 * width / w0 / 2) * 2)
    cmd = ["ffmpeg", "-v", "error", "-ss", f"{start:.3f}", "-i", str(src)]
    if duration is not None:
        cmd += ["-t", f"{duration:.3f}"]
    cmd += ["-vf", f"fps={fps},scale={width}:{height}", "-f", "rawvideo", "-pix_fmt", "bgr24", "-"]
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    size = width * height * 3
    i = 0
    try:
        while True:
            buf = proc.stdout.read(size)
            if len(buf) < size:
                break
            yield start + i / fps, np.frombuffer(buf, np.uint8).reshape(height, width, 3)
            i += 1
    finally:
        proc.stdout.close()
        proc.wait()


_LOUD_RE = re.compile(r"I:\s+(-?[\d.]+) LUFS.*?LRA:\s+([\d.]+) LU.*?Peak:\s+(-?[\d.]+) dBFS", re.S)


def measure_loudness(path: Path) -> dict:
    p = subprocess.run(["ffmpeg", "-nostats", "-i", str(path), "-filter_complex", "ebur128=peak=true", "-f", "null", "-"],
                       capture_output=True, text=True, timeout=600)
    m = _LOUD_RE.search(p.stderr.split("Summary:")[-1])
    if not m:
        return {}
    return {"integrated_lufs": float(m.group(1)), "lra": float(m.group(2)), "true_peak_db": float(m.group(3))}


def detect_black_and_freeze(path: Path) -> dict:
    p = subprocess.run(["ffmpeg", "-i", str(path), "-vf", "blackdetect=d=0.5:pix_th=0.10,freezedetect=n=0.003:d=2",
                        "-an", "-f", "null", "-"], capture_output=True, text=True, timeout=900)
    black = re.findall(r"black_start:([\d.]+) black_end:([\d.]+)", p.stderr)
    freeze = re.findall(r"freeze_duration: ([\d.]+)", p.stderr)
    return {"black": [(float(a), float(b)) for a, b in black], "freeze_durations": [float(f) for f in freeze]}
