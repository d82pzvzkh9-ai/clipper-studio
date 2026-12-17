"""Continuous Optimisation: turns measured performance into future decisions.

* Hook priors: per platform, which hook types win → soft prompt hints + a bounded score bonus
  (only once an arm has enough clips).
* Schedule: if a default time window loses clearly to another window, propose (or auto-apply)
  moving that slot. Every change is logged in `growth_decisions` with its evidence.
* Guardrails: minimum samples per arm, a probability threshold, exploration never switched off.
"""

from __future__ import annotations

from collections import Counter
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.growth import analytics as an
from app.growth import config as gcfg
from app.growth.analyst import report, save
from app.growth.stats import DECISION_P, MIN_N, MIN_N_SCHEDULE, arm_stats, p_better
from app.models import GrowthDecision, Setting

PRIORS_KEY = "growth:priors"
MAX_HOOK_BONUS = 0.5


def hook_priors(rs: list[dict]) -> dict:
    """Score bonus per hook type (pooled over platforms, n-weighted) and prompt text."""
    bonus_parts: dict[str, list[tuple[float, int]]] = {}
    lines, untested = [], set()
    for p in gcfg.PLATFORMS:
        grp = an.groups(rs, "hook_type", p)
        grp.pop("unlabelled", None)
        if not grp:
            continue
        arms = arm_stats(grp)
        strong = [a for a in arms if a["n"] >= MIN_N]
        for a in strong:
            bonus_parts.setdefault(a["arm"], []).append((a["posterior_mean"], a["n"]))
        good = [a["arm"] for a in arms if a["n"] >= 3 and a["posterior_mean"] > 0.15][:3]
        weak = [a["arm"] for a in arms if a["n"] >= MIN_N and a["posterior_mean"] < -0.15]
        if good:
            lines.append(f"On {p}, openings of type {', '.join(good)} have performed best so far.")
        if weak:
            lines.append(f"On {p}, {', '.join(weak)} openings have underperformed.")
        untested |= {a["arm"] for a in arms if a["n"] < 3}
    bonus = {}
    for h, parts in bonus_parts.items():
        n = sum(k for _, k in parts)
        mean = sum(m * k for m, k in parts) / n
        bonus[h] = round(max(-MAX_HOOK_BONUS, min(MAX_HOOK_BONUS, mean * 0.5)), 2)
    if untested:
        lines.append("Under-tested hook types worth trying when the footage supports them: " + ", ".join(sorted(untested))
                     + ".")
    return {"hook_bonus": bonus, "prompt": " ".join(lines) or None}


def duration_hint(rs: list[dict]) -> str | None:
    hints = []
    for p in gcfg.PLATFORMS:
        grp = an.groups(rs, "duration_bucket", p)
        arms = arm_stats(grp) if len(grp) > 1 else []
        if arms and arms[0]["n"] >= MIN_N and arms[0]["p_best"] >= DECISION_P:
            hints.append(f"{p}: {arms[0]['arm']}")
    return ("Clip lengths that performed best (within the campaign's limits): " + "; ".join(hints) + ".") if hints else None


def _typical_time(rs: list[dict], platform: str, window: str) -> str:
    hours = Counter(r["local_hour"] for r in rs if r["platform"] == platform and r["window"] == window)
    h = hours.most_common(1)[0][0] if hours else gcfg.WINDOWS[window][0]
    return f"{h:02d}:30" if window != "late_evening" else f"{h:02d}:00"


def schedule_proposals(db: Session, rs: list[dict], cfg: dict) -> list[GrowthDecision]:
    made = []
    for p in gcfg.PLATFORMS:
        grp = an.groups(rs, "window", p)
        sched_windows = {gcfg.window_of(gcfg.hhmm(t)[0]) for ts in cfg["platforms"][p]["schedule"].values() for t in ts}
        candidates = {w: xs for w, xs in grp.items() if len(xs) >= MIN_N_SCHEDULE}
        for w in sched_windows:
            if w not in candidates:
                continue
            others = [(o, p_better(xs, candidates[w])) for o, xs in candidates.items() if o != w]
            if not others:
                continue
            best, prob = max(others, key=lambda x: x[1])
            if prob < DECISION_P:
                continue
            open_ = db.scalar(select(GrowthDecision).where(GrowthDecision.kind == "schedule_window",
                                                           GrowthDecision.platform == p,
                                                           GrowthDecision.status == "proposed"))
            if open_ and open_.change.get("from_window") == w:
                continue
            to_time = _typical_time(rs, p, best)
            d = GrowthDecision(kind="schedule_window", platform=p,
                               summary=f"Move {p} posts from the {w} window to {to_time} ({best}): "
                                       f"P(better) {prob:.0%} with {len(candidates[best])} vs {len(candidates[w])} clips.",
                               change={"from_window": w, "to_window": best, "to_time": to_time},
                               evidence={"p_better": round(prob, 3), "n_from": len(candidates[w]),
                                         "n_to": len(candidates[best])})
            db.add(d)
            made.append(d)
    db.flush()
    return made


def apply(db: Session, decision: GrowthDecision) -> dict:
    if decision.status != "proposed":
        raise ValueError(f"decision is already {decision.status}")
    if decision.kind != "schedule_window":
        raise ValueError(f"cannot apply {decision.kind}")
    cfg = gcfg.get_config(db)
    sched = cfg["platforms"][decision.platform]["schedule"]
    ch = decision.change
    new = {d: sorted({ch["to_time"] if gcfg.window_of(gcfg.hhmm(t)[0]) == ch["from_window"] else t for t in ts})
           for d, ts in sched.items()}
    saved = gcfg.save_config(db, {"platforms": {decision.platform: {"schedule": new}}})
    decision.status = "applied"
    return saved


def save_priors(db: Session, priors: dict) -> None:
    row = db.get(Setting, PRIORS_KEY)
    if row is None:
        db.add(Setting(key=PRIORS_KEY, value=priors))
    else:
        row.value = priors


def get_priors(db: Session) -> dict:
    row = db.get(Setting, PRIORS_KEY)
    return row.value if row else {"hook_bonus": {}, "prompt": None, "duration": None}


def run(db: Session, *, use_ai: bool = False, now: datetime | None = None) -> dict:
    """Daily: analyst report, hook/duration priors for the moment finder, schedule proposals."""
    now = now or datetime.now(timezone.utc)
    cfg = gcfg.get_config(db)
    rs = an.rows(db, now=now)
    rep = report(db, use_ai=use_ai, now=now)
    save(db, rep)
    priors = hook_priors(rs)
    priors["duration"] = duration_hint(rs)
    priors["updated_at"] = now.isoformat()
    save_priors(db, priors)
    props = schedule_proposals(db, rs, cfg)
    applied = 0
    if cfg.get("auto_apply_schedule"):
        for d in props:
            apply(db, d)
            applied += 1
    return {"posts": rep["posts"], "scored": rep["scored"], "proposals": len(props), "applied": applied}


def prompt_hint(db: Session) -> str | None:
    pr = get_priors(db)
    parts = [x for x in (pr.get("prompt"), pr.get("duration")) if x]
    return " ".join(parts) or None
