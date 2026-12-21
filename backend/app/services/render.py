"""Vertical short-form rendering with FFmpeg.

Output: 1080×1920, 9:16, H.264 High (yuv420p), AAC 48 kHz, ≤60 fps, loudness-normalised
to −14 LUFS, faststart MP4. Burned-in subtitles (ASS via libass) with active-word
highlight, placed inside the platform-safe area. The advertising disclosure goes on the
first caption line, not in the video; it is only burned in at the top when BURN_IN_DISCLOSURE is set.

The renderer is driven by an *edit plan* (JSON) so QC can adjust it and re-render,
and the user can correct it manually.
"""

from __future__ import annotations

import re
from pathlib import Path

import cv2
import numpy as np

from app.services.media import iter_frames, probe, run
from app.services.signals import detect_faces

OUT_W, OUT_H = 1080, 1920
# Safe area (fraction of height/width) that avoids TikTok/Reels/Shorts UI overlays.
SAFE = {"top": 0.11, "bottom": 0.24, "right": 0.13, "left": 0.06}
FONT_DIRS = ["/usr/share/fonts/opentype/inter", "/usr/share/fonts/truetype/inter", "/usr/share/fonts"]

MAX_INNER_GAP = 0.8   # silences longer than this inside a clip are shortened
KEEP_GAP = 0.3        # ... to this


# ----------------------------------------------------------------------------- edit plan


def build_segments(start: float, end: float, words: list[dict], audio_events: list[dict],
                   remove_silence: bool = True) -> list[list[float]]:
    """Keep [start,end] but shorten long silent gaps between words (never across laughter/reactions)."""
    if not remove_silence:
        return [[start, end]]
    ws = [w for w in words if w["s"] >= start - 0.05 and w["e"] <= end + 0.05]
    reactions = [(e["t"], e["end"]) for e in audio_events if e["type"] in {"laughter_like", "energy_burst"}]
    segs: list[list[float]] = []
    seg_start = start
    for a, b in zip(ws, ws[1:]):
        gap = b["s"] - a["e"]
        if gap > MAX_INNER_GAP and not any(r0 < b["s"] and r1 > a["e"] for r0, r1 in reactions):
            cut_a = a["e"] + KEEP_GAP / 2
            cut_b = b["s"] - KEEP_GAP / 2
            segs.append([round(seg_start, 3), round(cut_a, 3)])
            seg_start = cut_b
    segs.append([round(seg_start, 3), round(end, 3)])
    return [s for s in segs if s[1] - s[0] > 0.2]


def map_time(t: float, segments: list[list[float]]) -> float | None:
    """Source time → output time (None if t falls in a removed gap)."""
    acc = 0.0
    for s, e in segments:
        if s <= t <= e:
            return acc + (t - s)
        acc += e - s
    return None


def output_duration(segments: list[list[float]]) -> float:
    return sum(e - s for s, e in segments)


def shot_cuts(src: Path, start: float, duration: float, *, threshold: float = 0.3) -> list[float]:
    """Exact camera cuts (source time) between start and start+duration, at full frame rate."""
    import subprocess

    cmd = ["ffmpeg", "-v", "info", "-ss", f"{start:.3f}", "-t", f"{duration:.3f}", "-i", str(src), "-an",
           "-vf", f"scale=160:-2,select='gt(scene,{threshold})',showinfo", "-f", "null", "-"]
    out = subprocess.run(cmd, capture_output=True, text=True).stderr
    cuts = [start + float(m) for m in re.findall(r"pts_time:([0-9.]+)", out)]
    return [round(c, 3) for c in cuts if 0.05 < c - start < duration - 0.02]


def track_subject(src: Path, segments: list[list[float]], src_w: int, src_h: int, *, fps: float = 4.0) -> dict:
    """Decide layout and a crop path (output-time keyframes of the crop centre, 0..1).

    The crop never pans. It holds one position per shot and jumps only on a real camera cut, on a
    join between segments, or when the speaker inside a wide shot changes for longer than a moment.
    (A smooth pan that started just before a camera cut showed up as a stutter on the phone.)"""
    if src_w / src_h <= 9 / 16 + 0.02:
        return {"layout": "native", "keyframes": []}
    samples: list[tuple[float, list, list]] = []  # (out_t, faces, mouth activity per face)
    bounds: list[float] = []                       # output times where the picture itself changes
    acc = 0.0
    for s, e in segments:
        if acc > 0:
            bounds.append(round(acc, 3))
        bounds += [round(acc + (c - s), 3) for c in shot_cuts(src, s, e - s)]
        prev = None
        for t, img in iter_frames(src, fps=fps, width=480, start=s, duration=e - s):
            faces = detect_faces(img)
            gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
            act = []
            for f in faces:
                h, w = gray.shape
                x0, x1 = int((f.x - f.w / 2) * w), int((f.x + f.w / 2) * w)
                y0, y1 = int(f.y * h), int((f.y + f.h / 2) * h)  # lower half = mouth region
                if prev is not None and x1 > x0 and y1 > y0:
                    act.append(float(np.abs(gray[y0:y1, x0:x1].astype(np.int16) - prev[y0:y1, x0:x1]).mean()))
                else:
                    act.append(0.0)
            prev = gray
            samples.append((acc + (t - s), faces, act))
        acc += e - s
    total = acc

    with_faces = [x for x in samples if x[1]]
    if not samples or len(with_faces) < 0.4 * len(samples):
        return {"layout": "fit", "keyframes": [], "face_coverage": round(len(with_faces) / max(1, len(samples)), 2)}

    crop_frac = (src_h * 9 / 16) / src_w  # crop width as fraction of source width
    edges = [0.0] + sorted(b for b in set(bounds) if 0 < b < total) + [total + 1]
    keyframes: list[list[float]] = []
    cur: float | None = None
    for a, b in zip(edges, edges[1:]):
        # pick the active face per sample (mouth activity, size, stickiness), inside this shot only
        picks: list[tuple[float, float]] = []
        c = None
        for t, faces, act in (x for x in samples if a <= x[0] < b):
            if not faces:
                continue
            i = max(range(len(faces)), key=lambda i: act[i] * 2 + faces[i].w * 10 +
                    (1.5 if c is not None and abs(faces[i].x - c) < crop_frac / 3 else 0))
            c = faces[i].x
            picks.append((t, c))
        if not picks:
            x = cur if cur is not None else 0.5
            keyframes.append([a, x])
            cur = x
            continue
        # group consecutive picks on the same person; a switch has to last >= 1.5 s to count
        runs: list[list] = []
        for t, x in picks:
            if runs and abs(x - float(np.median(runs[-1][1]))) < crop_frac * 0.5:
                runs[-1][1].append(x)
            else:
                runs.append([t, [x]])
        merged: list[list] = []
        for r in runs:
            if merged and len(r[1]) / fps < 1.5:
                merged[-1][1] += r[1]
            else:
                merged.append(r)
        for k, (t, xs) in enumerate(merged):
            cur = float(np.median(xs))
            keyframes.append([a if k == 0 else t, cur])
    out = [keyframes[0]]
    for kf in keyframes[1:]:
        if abs(kf[1] - out[-1][1]) * src_w >= 2:   # drop keyframes that do not move the crop
            out.append(kf)
    return {"layout": "track", "keyframes": [[round(t, 3), round(min(1, max(0, x)), 4)] for t, x in out[:200]],
            "face_coverage": round(len(with_faces) / len(samples), 2)}


def output_cuts(src: Path, ss: float, dur: float, rel: list[list[float]], *, threshold: float = 0.3) -> list[float]:
    """Camera cuts and segment joins on the exact timeline the crop filter sees (same seek, trim and concat)."""
    import subprocess

    fc = [f"[0:v]trim=start={s:.3f}:end={e:.3f},setpts=PTS-STARTPTS[v{i}]" for i, (s, e) in enumerate(rel)]
    fc.append("".join(f"[v{i}]" for i in range(len(rel))) + f"concat=n={len(rel)}:v=1:a=0,scale=160:-2,"
              f"select='gt(scene,{threshold})',showinfo[out]")
    cmd = ["ffmpeg", "-v", "info", "-ss", f"{ss:.3f}", "-t", f"{dur:.3f}", "-i", str(src),
           "-filter_complex", ";".join(fc), "-map", "[out]", "-f", "null", "-"]
    err = subprocess.run(cmd, capture_output=True, text=True).stderr
    return [float(m) for m in re.findall(r"pts_time:([0-9.]+)", err)]


def snap_to_cuts(keyframes: list[list[float]], cuts: list[float], *, window: float = 0.15) -> list[list[float]]:
    """Move each crop change onto the first frame of the nearby camera cut, so no frame of the new shot
    is shown with the old framing (a one-frame flash)."""
    out = [list(k) for k in keyframes]
    for k in out[1:]:
        near = [c for c in cuts if abs(c - k[0]) <= window]
        if near:
            k[0] = min(near, key=lambda c: abs(c - k[0]))
    return out


def crop_x_expr(keyframes: list[list[float]], src_w: int, crop_w: int) -> str:
    """Piecewise-constant crop-x expression: hold each position and jump at the keyframe time.

    No eased pans: a pan that crosses a camera cut looks like a stutter."""
    def px(c: float) -> int:
        return int(min(max(c * src_w - crop_w / 2, 0), src_w - crop_w))

    if not keyframes:
        return str(px(0.5))
    expr = str(px(keyframes[-1][1]))
    for i in range(len(keyframes) - 1, 0, -1):
        # the frame at the keyframe time itself already gets the new framing
        expr = f"if(lt(t,{max(0.0, keyframes[i][0] - 0.005):.4f}),{px(keyframes[i - 1][1])},{expr})"
    return expr



# ----------------------------------------------------------------------------- subtitles


def _ass_time(t: float) -> str:
    t = max(0.0, t)
    h = int(t // 3600)
    m = int(t % 3600 // 60)
    s = t % 60
    return f"{h}:{m:02d}:{s:05.2f}"


def _esc(text: str) -> str:
    return text.replace("\\", "").replace("{", "(").replace("}", ")").replace("\n", " ")


def group_words(words: list[dict], max_words: int = 3, max_chars: int = 18) -> list[list[dict]]:
    groups: list[list[dict]] = []
    cur: list[dict] = []
    for w in words:
        text_len = sum(len(x["w"]) + 1 for x in cur) + len(w["w"])
        if cur and (len(cur) >= max_words or text_len > max_chars or w["s"] - cur[-1]["e"] > 0.5):
            groups.append(cur)
            cur = []
        cur.append(w)
        if re.search(r"[.!?,;:]$", w["w"]):
            groups.append(cur)
            cur = []
    if cur:
        groups.append(cur)
    return groups


def build_ass(words_out: list[dict], *, disclosure: str | None, duration: float, emphasis: list[str] | None = None,
              highlight_color: str = "&H0000E5FF&", position: float = 0.70, uppercase: bool = False,
              font: str = "Inter", font_size: int = 76, hook_text: str | None = None, hook_s: float = 3.0) -> str:
    """words_out: words already mapped to output time. `hook_text` is shown as a title for the first `hook_s`
    seconds (campaigns often require a hook in the first 3 s, "in beeld of gesproken")."""
    margin_v = int(OUT_H * (1 - position))
    margin_v = max(margin_v, int(OUT_H * SAFE["bottom"]))
    margin_r = int(OUT_W * SAFE["right"])
    margin_l = int(OUT_W * SAFE["left"]) + (margin_r - int(OUT_W * SAFE["left"])) // 2
    emph = {e.lower().strip(".,!?") for e in (emphasis or [])}
    head = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {OUT_W}
PlayResY: {OUT_H}
WrapStyle: 0
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Sub,{font},{font_size},&H00FFFFFF,&H00FFFFFF,&H00000000,&H64000000,-1,0,0,0,100,100,0,0,1,6,2,2,{margin_l},{margin_r},{margin_v},1
Style: Disclosure,{font},38,&H00FFFFFF,&H00FFFFFF,&H00000000,&H8C000000,-1,0,0,0,100,100,1,0,3,10,0,8,60,60,{int(OUT_H * SAFE['top'])},1
Style: Hook,{font},84,&H00FFFFFF,&H00FFFFFF,&H00000000,&H00000000,-1,0,0,0,100,100,0,0,3,18,0,8,{margin_l},{margin_r},{int(OUT_H * SAFE['top']) + 110},1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    lines = []
    if disclosure:
        lines.append(f"Dialogue: 1,{_ass_time(0)},{_ass_time(duration)},Disclosure,,0,0,0,,{_esc(disclosure)}")
    if hook_text and hook_text.strip():
        end = min(hook_s, duration)
        lines.append(f"Dialogue: 2,{_ass_time(0)},{_ass_time(end)},Hook,,0,0,0,,{{\\fad(0,250)}}{_esc(hook_text.strip())}")
    groups = group_words(words_out)
    for gi, g in enumerate(groups):
        g_start = g[0]["s"]
        g_end = g[-1]["e"] + 0.12
        if gi + 1 < len(groups):  # never show two subtitle lines at once
            g_end = min(g_end, groups[gi + 1][0]["s"])
        for i, w in enumerate(g):
            seg_start = g_start if i == 0 else w["s"]
            seg_end = g[i + 1]["s"] if i + 1 < len(g) else g_end
            if seg_end <= seg_start:
                continue
            parts = []
            for j, x in enumerate(g):
                t = x["w"].upper() if uppercase else x["w"]
                t = _esc(t)
                if j == i:
                    parts.append(f"{{\\c{highlight_color}\\fscx108\\fscy108}}{t}{{\\r}}")
                elif x["w"].lower().strip(".,!?") in emph:
                    parts.append(f"{{\\c&H0066FF66&}}{t}{{\\r}}")
                else:
                    parts.append(t)
            lines.append(f"Dialogue: 0,{_ass_time(seg_start)},{_ass_time(seg_end)},Sub,,0,0,0,,{' '.join(parts)}")
    return head + "\n".join(lines) + "\n"


ZOOM = 1.12  # punch-in factor


def auto_zooms(words_out: list[dict], duration: float, *, first: float = 3.0, every: float = 4.0,
               hold: float = 3.0) -> list[list[float]]:
    """Punch-in windows (output time) that start on a sentence/phrase start, so the frame changes every few
    seconds without a slow, stuttery zoom. Hard cuts between 1.0x and ZOOM only."""
    starts = [g[0]["s"] for g in group_words(words_out)]
    out, t = [], first
    while t < duration - 1.5:
        s = min((x for x in starts if x >= t), default=None)
        if s is None or s > t + 1.5:
            s = t
        e = min(s + hold, duration)
        nxt = min((x for x in starts if x >= s + hold - 0.5 and x <= s + hold + 1.0), default=None)
        if nxt is not None:
            e = min(nxt, duration)
        if e - s >= 1.5:
            out.append([round(s, 3), round(e, 3)])
        t = e + every
    return out


def zoom_filter(zooms: list[list[float]], label_in: str, label_out: str) -> str:
    """Overlay a centred, slightly raised ZOOM crop during each window (no animation: hard punch-ins)."""
    zw = int(OUT_W * ZOOM) // 2 * 2
    zh = int(OUT_H * ZOOM) // 2 * 2
    x = (zw - OUT_W) // 2
    y = int((zh - OUT_H) * 0.35)
    en = "+".join(f"between(t,{a:.3f},{b - 0.001:.3f})" for a, b in zooms)
    return (f"[{label_in}]split[zb][zs];[zs]scale={zw}:{zh}:flags=lanczos,crop={OUT_W}:{OUT_H}:{x}:{y}[zz];"
            f"[zb][zz]overlay=0:0:enable='{en}'[{label_out}]")


def map_words(words: list[dict], segments: list[list[float]]) -> list[dict]:
    out = []
    for w in words:
        s = map_time(w["s"], segments)
        e = map_time(w["e"], segments)
        if s is None and e is None:
            continue
        if s is None:
            s = max(0.0, e - (w["e"] - w["s"]))
        if e is None:
            e = s + (w["e"] - w["s"])
        out.append({**w, "s": round(s, 3), "e": round(e, 3)})
    return out


# ----------------------------------------------------------------------------- render


def font_dir() -> str:
    for d in FONT_DIRS:
        if Path(d).exists():
            return d
    return "/usr/share/fonts"


# Upload-safe encoding. TikTok/Shorts re-encode every upload and start playback from the
# first keyframe at a low rung; a 1 s closed GOP, constant frame rate, no B-frames (so the
# video needs no edit-list shift and its first frame sits at t=0) and a generous bitrate
# keep the opening seconds clean after their transcode.
UPLOAD_AUDIO_ARGS = ["-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2"]
UPLOAD_MUX_ARGS = ["-movflags", "+faststart"]


def upload_video_args(fps: int, plan: dict | None = None) -> list[str]:
    plan = plan or {}
    return ["-c:v", "libx264", "-preset", plan.get("preset", "slow"), "-crf", str(plan.get("crf", 17)),
            "-profile:v", "high", "-level", "4.2", "-pix_fmt", "yuv420p",
            "-maxrate", "20M", "-bufsize", "40M",
            "-g", str(fps), "-keyint_min", str(fps), "-bf", "0",
            "-x264-params", "open-gop=0:scenecut=40",
            "-fps_mode", "cfr", "-r", str(fps),
            "-color_primaries", "bt709", "-color_trc", "bt709", "-colorspace", "bt709", "-color_range", "tv"]


def render(src: Path, out: Path, plan: dict, words: list[dict], work: Path) -> dict:
    info = probe(src)
    W, H = info["width"], info["height"]
    fps = info["fps"] or 30
    out_fps = 30 if fps < 23 else min(60, round(fps)) if fps <= 61 else 30
    segments = plan["segments"]
    seg0 = segments[0][0]
    total_in = segments[-1][1] - seg0
    pre = min(1.0, seg0)
    ss = seg0 - pre
    rel = [[s - ss, e - ss] for s, e in segments]
    dur = output_duration(segments)

    # a word belongs to the clip if most of it is inside (no dangling last word of the previous sentence)
    words_out = map_words([w for w in words if (w["s"] + w["e"]) / 2 >= segments[0][0]
                           and (w["s"] + w["e"]) / 2 <= segments[-1][1]], segments)
    # a word that runs past the cut (long trailing word timestamps) ends with the clip
    words_out = [{**w, "e": min(w["e"], dur)} for w in words_out if w["s"] < dur]
    ass_path = work / "subs.ass"
    ass_path.write_text(build_ass(words_out, disclosure=plan.get("disclosure"), duration=dur,
                                  emphasis=plan.get("emphasis"), position=plan.get("subtitle_position", 0.70),
                                  uppercase=plan.get("uppercase", False), hook_text=plan.get("hook_text")),
                    encoding="utf-8")

    fc = []
    for i, (s, e) in enumerate(rel):
        fc.append(f"[0:v]trim=start={s:.3f}:end={e:.3f},setpts=PTS-STARTPTS[v{i}]")
        fc.append(f"[0:a]atrim=start={s:.3f}:end={e:.3f},asetpts=PTS-STARTPTS,afade=t=in:d=0.02,"
                  f"afade=t=out:st={max(0, e - s - 0.03):.3f}:d=0.03[a{i}]")
    n = len(rel)
    fc.append("".join(f"[v{i}][a{i}]" for i in range(n)) + f"concat=n={n}:v=1:a=1[vc][ac]")
    layout = plan.get("layout", "track")
    subs = f"subtitles=filename='{ass_path}':fontsdir='{font_dir()}'"
    if layout == "track":
        cw = int(H * 9 / 16) // 2 * 2
        kfs = snap_to_cuts(plan.get("keyframes") or [],
                           output_cuts(src, ss, total_in + pre + 0.5, rel))
        x = crop_x_expr(kfs, W, cw)
        zooms = plan.get("zooms")
        if zooms is None:
            zooms = auto_zooms(words_out, dur) if plan.get("auto_zoom", True) else []
        if zooms:
            fc.append(f"[vc]crop=w={cw}:h={H}:x='{x}':y=0,scale={OUT_W}:{OUT_H}:flags=lanczos,setsar=1,fps={out_fps}[vb]")
            fc.append(zoom_filter(zooms, "vb", "vz"))
            fc.append(f"[vz]{subs}[vout]")
        else:
            fc.append(f"[vc]crop=w={cw}:h={H}:x='{x}':y=0,scale={OUT_W}:{OUT_H}:flags=lanczos,setsar=1,fps={out_fps},{subs}[vout]")
    elif layout == "native":
        fc.append(f"[vc]scale={OUT_W}:{OUT_H}:force_original_aspect_ratio=decrease:flags=lanczos,"
                  f"pad={OUT_W}:{OUT_H}:(ow-iw)/2:(oh-ih)/2:black,setsar=1,fps={out_fps},{subs}[vout]")
    else:  # fit: full frame over blurred fill
        zoom = plan.get("fit_zoom", 1.0)
        fg_w = int(OUT_W * zoom) // 2 * 2
        fc.append(f"[vc]split[bg][fg];[bg]scale=270:480:force_original_aspect_ratio=increase,crop=270:480,"
                  f"gblur=sigma=12,scale={OUT_W}:{OUT_H},eq=brightness=-0.10[bgb];"
                  f"[fg]scale={fg_w}:-2:flags=lanczos[fgs];[bgb][fgs]overlay=(W-w)/2:(H-h)/2-80,setsar=1,fps={out_fps},{subs}[vout]")
    lufs = plan.get("loudness_lufs", -14)
    # Audio already starts at t=0 (asetpts + concat). aresample async/first_pts padded and stretched it here:
    # re-transcription WER went from 10% to 38% in the real-Whisper test.
    # loudnorm buffers ~3 s and then releases that audio with bunched, duplicate timestamps: phones then
    # play the first seconds garbled and drop the voice. Rebuild the timestamps from the sample count
    # (the audio is continuous from t=0), without stretching or padding anything.
    fc.append(f"[ac]loudnorm=I={lufs}:TP=-1.5:LRA=11,aresample=48000,asetpts=N/SR/TB[aout]")

    cmd = ["ffmpeg", "-y", "-v", "error", "-ss", f"{ss:.3f}", "-t", f"{total_in + pre + 0.5:.3f}", "-i", str(src),
           "-filter_complex", ";".join(fc), "-map", "[vout]", "-map", "[aout]",
           *upload_video_args(out_fps, plan), *UPLOAD_AUDIO_ARGS, *UPLOAD_MUX_ARGS, str(out)]
    run(cmd, timeout=3600)
    thumb = out.with_suffix(".jpg")
    run(["ffmpeg", "-y", "-v", "error", "-ss", f"{min(1.0, dur / 3):.2f}", "-i", str(out), "-frames:v", "1",
         "-q:v", "3", str(thumb)])
    return {"duration": round(dur, 3), "ass": ass_path, "thumbnail": thumb, "words_out": words_out,
            "fps": out_fps, "layout": layout}


def default_plan(start: float, end: float, words: list[dict], signals: dict, src: Path, info: dict,
                 *, disclosure: str | None, remove_silence: bool = True) -> dict:
    segs = build_segments(start, end, words, signals.get("audio", {}).get("events", []), remove_silence)
    tr = track_subject(src, segs, info["width"], info["height"])
    return {"segments": segs, "layout": tr["layout"], "keyframes": tr.get("keyframes", []),
            "face_coverage": tr.get("face_coverage"), "disclosure": disclosure, "subtitle_position": 0.70,
            "emphasis": [], "loudness_lufs": -14, "remove_silence": remove_silence, "version": 1}


def perceptual_hash(video: Path, at: float = 1.0) -> str:
    """64-bit average hash of a frame; used to detect duplicate clips."""
    from app.services.media import grab_frame

    data = np.frombuffer(grab_frame(video, at, width=160), np.uint8)
    img = cv2.imdecode(data, cv2.IMREAD_GRAYSCALE)
    small = cv2.resize(img, (8, 8), interpolation=cv2.INTER_AREA).astype(np.float32)
    bits = (small > small.mean()).flatten()
    return "".join("1" if b else "0" for b in bits)


def hamming(a: str, b: str) -> int:
    return sum(x != y for x, y in zip(a, b)) + abs(len(a) - len(b))
