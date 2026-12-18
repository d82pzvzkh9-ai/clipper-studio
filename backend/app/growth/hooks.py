"""Hook library (docs/growth/VIRAL_HOOK_LIBRARY.md) in machine-usable form.

The moment judge labels each clip with one `hook_type`; the analyst compares hook types on real
performance and the optimizer feeds the results back into the prompt as soft priors.
"""

from __future__ import annotations

HOOKS: dict[str, str] = {
    "bold_claim": "Bold statement: a strong, clear opinion or conclusion as the first line",
    "contrarian": "Counter-intuitive / myth-buster: contradicts a common belief, the reason follows",
    "question": "Direct question that the clip answers clearly before it ends",
    "curiosity_gap": "Open loop ('this is why…'): announces something that is revealed in the last third",
    "cold_open_peak": "Starts in the middle of the highest-energy moment (laugh, raised voice), context after",
    "reaction_first": "The visible reaction (laughing, shock, silence) is the first thing seen",
    "flash_forward": "1-2 s verbatim preview of the payoff, then the clip from the start (only if allowed)",
    "story_open": "Opens mid-story on a concrete scene (time, place, person)",
    "number_list": "Numbered promise ('three mistakes…'); every promised item is in the clip",
    "direct_address": "Speaks to the viewer ('if you train every day…', 'you know that feeling?')",
    "confession": "Personal revelation or behind-the-scenes admission",
    "conflict": "Good-natured disagreement between speakers; viewers take sides",
    "surprising_fact": "A concrete surprising fact or number, quoted from the speaker",
    "relatable_pain": "Names a frustration the target viewer recognises",
    "punchline": "Short set-up with the punchline within 5 seconds",
    "other": "None of the above",
}
HOOK_TYPES = list(HOOKS)

GROUND_RULES = """Hook rules (never break these):
- The opening line is a verbatim quote from the footage, and any on-screen title is a faithful, neutral paraphrase.
- The clip must pay off its hook inside the clip. No claims the speaker did not make; no meaning-changing cuts.
- No added medical, health or financial claims, no unrelated famous names, no rage bait or clickbait."""


def normalise(hook_type: str | None) -> str:
    h = (hook_type or "").strip().lower().replace("-", "_").replace(" ", "_")
    return h if h in HOOKS else "other"


def prompt_block(allow_flash_forward: bool = False) -> str:
    lines = [f"- {k}: {v}" for k, v in HOOKS.items() if k != "other" and (allow_flash_forward or k != "flash_forward")]
    return ("Label every kept clip with the single hook_type that dominates its first 3 seconds:\n" + "\n".join(lines)
            + "\n" + GROUND_RULES)
