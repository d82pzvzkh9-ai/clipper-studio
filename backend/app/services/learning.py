"""Performance analytics and the feedback loop into moment selection.

Performance index per published clip (not views alone):
    index = log10(views+1) * 0.4 + engagement_rate_z * 0.3 + retention_z * 0.3
where engagement_rate = (likes + 2·comments + 3·shares + 2·saves) / views and
retention = completion rate or avg watch seconds / clip length when the platform reports it.

Learned output (stored in `settings` as `learning:<campaign_id>` and `learning:global`):
* `category_bonus`: per moment category, a bonus in [-1, +1] applied to the overall score
* `weights`: score-dimension weights nudged toward dimensions that correlate with performance
* `insights`: a short text summary given to Claude as a soft prior
Minimum sample sizes prevent over-fitting on a handful of clips.
"""

from __future__ import annotations

import math
from collections import defaultdict

import numpy as np
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Clip, MetricSnapshot, Moment, Publication, Setting
from app.services.moments import DEFAULT_WEIGHTS, SCORE_KEYS

MIN_CLIPS = 6
MIN_PER_CATEGORY = 3


def latest_metrics(db: Session, campaign_id: str | None = None) -> list[dict]:
    q = (select(Publication, Clip, Moment).join(Clip, Clip.id == Publication.clip_id).join(Moment, Moment.id == Clip.moment_id)
         .where(Publication.status == "published"))
    if campaign_id:
        q = q.where(Clip.campaign_id == campaign_id)
    rows = []
    for pub, clip, mom in db.execute(q).all():
        snap = db.scalar(select(MetricSnapshot).where(MetricSnapshot.publication_id == pub.id)
                         .order_by(MetricSnapshot.captured_at.desc()).limit(1))
        if not snap or snap.views is None:
            continue
        dur = max(1.0, clip.end - clip.start)
        views = snap.views or 0
        eng = ((snap.likes or 0) + 2 * (snap.comments or 0) + 3 * (snap.shares or 0) + 2 * (snap.saves or 0)) / max(1, views)
        retention = snap.completion_rate if snap.completion_rate is not None else (
            snap.avg_watch_seconds / dur if snap.avg_watch_seconds else None)
        rows.append({"publication_id": pub.id, "platform": pub.platform, "clip_id": clip.id, "category": mom.category,
                     "scores": mom.scores, "overall": mom.overall, "views": views, "likes": snap.likes,
                     "comments": snap.comments, "shares": snap.shares, "saves": snap.saves,
                     "engagement_rate": eng, "retention": retention, "duration": dur, "campaign_id": clip.campaign_id})
    return rows


def _z(xs: list[float | None]) -> list[float]:
    vals = [x for x in xs if x is not None]
    if len(vals) < 2:
        return [0.0 for _ in xs]
    m, s = float(np.mean(vals)), float(np.std(vals)) or 1.0
    return [((x - m) / s) if x is not None else 0.0 for x in xs]


def performance_index(rows: list[dict]) -> list[float]:
    eng_z = _z([r["engagement_rate"] for r in rows])
    ret_z = _z([r["retention"] for r in rows])
    # normalise views within platform (platform reach differs)
    by_plat = defaultdict(list)
    for i, r in enumerate(rows):
        by_plat[r["platform"]].append(i)
    views_z = [0.0] * len(rows)
    for idxs in by_plat.values():
        z = _z([math.log10(rows[i]["views"] + 1) for i in idxs])
        for i, v in zip(idxs, z):
            views_z[i] = v
    return [0.4 * v + 0.3 * e + 0.3 * r for v, e, r in zip(views_z, eng_z, ret_z)]


def learn(db: Session, campaign_id: str | None) -> dict:
    rows = latest_metrics(db, campaign_id)
    out = {"n": len(rows), "category_bonus": {}, "weights": dict(DEFAULT_WEIGHTS), "insights": None}
    if len(rows) < MIN_CLIPS:
        out["insights"] = None
        return out
    perf = performance_index(rows)
    by_cat = defaultdict(list)
    for r, p in zip(rows, perf):
        by_cat[r["category"] or "other"].append(p)
    for cat, ps in by_cat.items():
        if len(ps) >= MIN_PER_CATEGORY:
            out["category_bonus"][cat] = round(max(-1.0, min(1.0, float(np.mean(ps)) * 0.6)), 2)
    # correlate each score dimension with performance; nudge weights (bounded ±40%)
    for k in SCORE_KEYS:
        xs = [r["scores"].get(k, 5) for r in rows]
        if np.std(xs) > 0:
            corr = float(np.corrcoef(xs, perf)[0, 1])
            if not math.isnan(corr):
                out["weights"][k] = round(DEFAULT_WEIGHTS[k] * (1 + 0.4 * corr), 3)
    best = sorted(out["category_bonus"].items(), key=lambda kv: -kv[1])
    top_dims = sorted(SCORE_KEYS, key=lambda k: -(out["weights"][k] / DEFAULT_WEIGHTS[k]))[:3]
    parts = []
    if best:
        parts.append("Best performing moment types: " + ", ".join(f"{c} ({b:+.1f})" for c, b in best[:3]))
        weak = [c for c, b in best if b < -0.2]
        if weak:
            parts.append("Weaker: " + ", ".join(weak))
    parts.append("Scores most linked to performance: " + ", ".join(top_dims))
    out["insights"] = ". ".join(parts) + f". Based on {len(rows)} published clips."
    return out


def save_learning(db: Session, campaign_id: str | None, data: dict) -> None:
    key = f"learning:{campaign_id or 'global'}"
    row = db.get(Setting, key)
    if row is None:
        db.add(Setting(key=key, value=data))
    else:
        row.value = data


def get_learning(db: Session, campaign_id: str | None) -> dict:
    for key in (f"learning:{campaign_id}", "learning:global"):
        if campaign_id is None and key.endswith("None"):
            continue
        row = db.get(Setting, key)
        if row and row.value.get("n", 0) >= MIN_CLIPS:
            return row.value
    return {"n": 0, "category_bonus": {}, "weights": dict(DEFAULT_WEIGHTS), "insights": None}
