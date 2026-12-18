"""AI Growth Analyst.

Builds a findings table from measured performance (deterministic, testable), then optionally
asks Claude to turn exactly that table into a short narrative. The narrative may not add facts.
"""

from __future__ import annotations

from datetime import datetime, timezone

from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.config import get_settings
from app.growth import analytics as an
from app.growth import config as gcfg
from app.growth.stats import MIN_N, MIN_N_SCHEDULE, arm_stats, clips_needed, confidence_label
from app.models import Setting

KEY = "growth:insights"
FEATURES = {"hook_type": "hook type", "window": "time window", "duration_bucket": "clip length",
            "weekday": "weekday", "category": "moment type"}
LOW_VIEWED_RATE = 0.6


class Narrative(BaseModel):
    summary: str = Field(description="3-5 sentences on what the data shows, only facts from the table")
    actions: list[str] = Field(description="Up to 5 concrete next steps, each tied to a finding in the table")


def _clip(r: dict) -> dict:
    return {k: r.get(k) for k in ("publication_id", "clip_id", "platform", "title", "url", "hook_type", "window",
                                   "duration", "growth_score", "retention", "share_rate")} | {
        "views": (r["primary"] or {}).get("views")}


def experiments(rs: list[dict]) -> list[dict]:
    out = []
    arm_keys = sorted({k for r in rs for k in r["arms"]})
    feats = list(FEATURES.items()) + [(f"arm:{k}", f"experiment '{k}'") for k in arm_keys]
    for p in gcfg.PLATFORMS:
        for feat, label in feats:
            grp = an.groups(rs, feat, p)
            if not grp:
                continue
            min_n = MIN_N_SCHEDULE if feat == "window" else MIN_N
            arms = arm_stats(grp)
            for a in arms:
                a["confidence"] = confidence_label(a["n"], a["p_best"], min_n)
                a["clips_needed"] = max(0, min_n - a["n"])
            out.append({"platform": p, "feature": feat, "label": label, "min_n": min_n, "arms": arms})
    return out


def weak_spots(rs: list[dict]) -> list[dict]:
    out = []
    for p in gcfg.PLATFORMS:
        pr = [r for r in rs if r["platform"] == p and r["primary"]]
        rets = sorted(r["retention"] for r in pr if r["retention"] is not None)
        q1 = rets[len(rets) // 4] if len(rets) >= 4 else None
        for r in pr:
            vr = r["primary"].get("viewed_rate")
            if vr is not None and vr < LOW_VIEWED_RATE:
                out.append({**_clip(r), "problem": "weak hook",
                            "detail": f"Only {vr:.0%} viewed instead of swiped away (target ≥ {LOW_VIEWED_RATE:.0%})."})
            elif q1 is not None and r["retention"] is not None and r["retention"] <= q1:
                out.append({**_clip(r), "problem": "poor retention",
                            "detail": f"Retention {r['retention']:.0%} is in the bottom quarter on {p}."})
    return out


def recommendations(exps: list[dict], weak: list[dict], n_scored: int) -> list[str]:
    recs = []
    for e in exps:
        top = e["arms"][0]
        if top["confidence"] == "confident" and len(e["arms"]) > 1:
            recs.append(f"{e['platform']}: {e['label']} '{top['arm']}' performs best "
                        f"(P(best) {top['p_best']:.0%}, n={top['n']}). Prioritise it and keep testing others at a low rate.")
        elif top["confidence"] == "early signal" and len(e["arms"]) > 1 and top["p_best"] >= 0.6:
            recs.append(f"{e['platform']}: {e['label']} '{top['arm']}' looks promising but has only {top['n']} clips; "
                        f"test it more before relying on it.")
    hooks = {w["hook_type"] for w in weak if w["problem"] == "weak hook"}
    if hooks:
        recs.append("Weak openings (low viewed-vs-swiped) on hook types: " + ", ".join(sorted(hooks))
                    + ". Start these clips closer to the strongest line.")
    if n_scored < MIN_N * 2:
        recs.append(f"Only {n_scored} posts are old enough to measure. Under ~{MIN_N * 2} posts per platform, treat every "
                    f"pattern as anecdotal. Detecting a 2x difference reliably takes about {clips_needed(0.8)} clips per "
                    "option.")
    return recs


def report(db: Session, *, use_ai: bool = False, now: datetime | None = None) -> dict:
    now = now or datetime.now(timezone.utc)
    rs = an.rows(db, now=now)
    scored = [r for r in rs if r["growth_score"] is not None]
    exps = experiments(rs)
    weak = weak_spots(rs)
    best, worst = {}, {}
    for p in gcfg.PLATFORMS:
        pr = sorted([r for r in scored if r["platform"] == p], key=lambda r: -r["growth_score"])
        best[p] = [_clip(r) for r in pr[:3]]
        worst[p] = [_clip(r) for r in pr[-3:][::-1]] if len(pr) > 3 else []
    out = {
        "generated_at": now.isoformat(), "posts": len(rs), "scored": len(scored),
        "platforms": an.platform_comparison(rs), "cross_platform": an.cross_platform(rs),
        "best": best, "worst": worst, "weak_spots": weak, "experiments": exps,
        "recommendations": recommendations(exps, weak, len(scored)), "narrative": None,
    }
    if use_ai and get_settings().anthropic_api_key and scored:
        out["narrative"] = narrate(out).model_dump()
    return out


def narrate(rep: dict) -> Narrative:
    import json

    from app.ai.claude import structured

    table = {k: rep[k] for k in ("posts", "scored", "platforms", "best", "worst", "weak_spots", "recommendations")}
    table["experiments"] = [{**e, "arms": e["arms"][:5]} for e in rep["experiments"]]
    return structured(
        Narrative,
        system="You are a growth analyst for a short-form clipping account. Summarise ONLY what the findings table "
               "shows. Never state a number or pattern that is not in the table. Treat 'early signal' and "
               "'not enough data' results as unproven. One successful clip never proves a rule.",
        content="<findings>\n" + json.dumps(table, ensure_ascii=False, default=str)[:60000] + "\n</findings>",
        purpose="growth_analyst", model=get_settings().claude_fast_model, effort="low", max_tokens=2000)


def save(db: Session, rep: dict) -> None:
    row = db.get(Setting, KEY)
    if row is None:
        db.add(Setting(key=KEY, value=rep))
    else:
        row.value = rep


def latest(db: Session) -> dict | None:
    row = db.get(Setting, KEY)
    return row.value if row else None
