"""Small, dependency-free statistics for comparing experiment arms.

Model: each observation is a growth score (roughly standard normal within a platform).
Per arm we use a normal posterior on the mean with a weak prior (mean 0, prior strength
`PRIOR_N` pseudo-observations), and Monte Carlo draws to estimate P(arm is best).
"""

from __future__ import annotations

import math

import numpy as np

PRIOR_N = 3.0
DECISION_P = 0.9
MIN_N = 10          # clips per arm before a default may change
MIN_N_SCHEDULE = 15  # time windows are noisier


def posterior(xs: list[float]) -> tuple[float, float]:
    """Posterior mean and standard deviation of an arm's mean score."""
    n = len(xs)
    if n == 0:
        return 0.0, 1.0
    sd = float(np.std(xs, ddof=1)) if n > 1 else 1.0
    sd = max(sd, 0.25)
    mean = float(np.sum(xs)) / (n + PRIOR_N)
    return mean, sd / math.sqrt(n + PRIOR_N)


def arm_stats(groups: dict[str, list[float]], *, seed: int = 7, draws: int = 4000) -> list[dict]:
    """Per arm: n, mean, 90% interval for the mean, probability of being the best arm."""
    names = [k for k in groups]
    if not names:
        return []
    rng = np.random.default_rng(seed)
    post = [posterior(groups[k]) for k in names]
    samples = np.stack([rng.normal(m, s, draws) for m, s in post])
    best = np.argmax(samples, axis=0)
    out = []
    for i, k in enumerate(names):
        m, s = post[i]
        xs = groups[k]
        out.append({"arm": k, "n": len(xs), "mean": round(float(np.mean(xs)), 3) if xs else None,
                    "posterior_mean": round(m, 3), "ci90": [round(m - 1.645 * s, 3), round(m + 1.645 * s, 3)],
                    "p_best": round(float(np.mean(best == i)), 3)})
    return sorted(out, key=lambda r: -r["p_best"])


def p_better(a: list[float], b: list[float], *, seed: int = 11, draws: int = 4000) -> float:
    """P(mean of a > mean of b)."""
    rng = np.random.default_rng(seed)
    (ma, sa), (mb, sb) = posterior(a), posterior(b)
    return float(np.mean(rng.normal(ma, sa, draws) > rng.normal(mb, sb, draws)))


def thompson_pick(groups: dict[str, list[float]], rng: np.random.Generator) -> str:
    """Sample one arm in proportion to its probability of being best."""
    names = list(groups)
    draws = [rng.normal(*posterior(groups[k])) for k in names]
    return names[int(np.argmax(draws))]


def confidence_label(n: int, p_best: float, min_n: int = MIN_N) -> str:
    if n < min_n:
        return "early signal" if n >= 3 else "not enough data"
    return "confident" if p_best >= DECISION_P else "inconclusive"


def clips_needed(effect_sd: float, power_z: float = 0.84, alpha_z: float = 1.96) -> int:
    """Clips per arm to detect an effect of `effect_sd` standard deviations (two-sided test)."""
    return math.ceil(2 * (alpha_z + power_z) ** 2 / effect_sd ** 2)
