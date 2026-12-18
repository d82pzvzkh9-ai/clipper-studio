# Viral hook library

_Version 1, 17 December 2026. Used by the moment finder (`backend/app/growth/hooks.py` holds the same IDs) to label every clip with a `hook_type`, and by the growth analyst to compare hook types on real performance._

## Ground rules (non-negotiable)

1. **The hook comes from the footage.** The opening line is a verbatim quote from the source, or the on-screen title is a faithful, neutral paraphrase of what is said in the clip. Never a claim the speaker did not make.
2. **The clip must pay off the hook.** If the hook raises a question, the answer is inside the clip. A hook the clip doesn't pay off hurts viewer satisfaction and breaks Clip Army rule 12 (no misleading captions, nothing out of context).
3. **No meaning-changing cuts.** Reordering is allowed only for the *flash-forward* hook below, only with verbatim audio, and only if the full context follows.
4. **No added medical, health or financial claims** in titles or captions, even if the speaker hints at them (e.g. Sportpoeder campaign).
5. **No unrelated famous names, rage bait or clickbait** (Clip Army rules 7 and 12).
6. **One hook per clip.** The label is the dominant technique of the first 3 seconds.

## How a hook is built in Clipper Studio

Three layers, all in the first 1–3 seconds:

| Layer | Source | Rule |
| --- | --- | --- |
| Spoken opening | The first words in the cut | Choose the start so the first sentence is the hook. Cut breaths and filler ("ja, dus, eh"). |
| On-screen title | Generated, 3–8 words, top third | Faithful paraphrase or quote. Visible from frame 1. |
| Visual | First frame | Speaker's face in frame, mid-expression, no black/transition frame. |

## The library

Each entry: ID (used in code), what it is, when it works best, what the AI looks for in the transcript, how to edit it, and the risk to watch.

### 1. `bold_claim` – Bold statement
- **What:** The speaker states a strong, clear opinion or conclusion.
- **Best for:** Expert podcasts, sport/health, business. Drives comments (agree/disagree).
- **Look for:** Declarative sentences with absolutes or strong judgement ("Dat is gewoon onzin", "Iedereen doet dit fout").
- **Edit:** Start exactly on the claim; the explanation follows.
- **Example (Sportpoeder):** "Rust is geen herstel."
- **Risk:** Must still be the speaker's view in full context; don't cut qualifiers that change the meaning.

### 2. `contrarian` – Counter-intuitive / myth-buster
- **What:** Contradicts common belief.
- **Best for:** Education, fitness, nutrition, money. High share potential ("did you know this?").
- **Look for:** "Iedereen denkt… maar", "Het klopt niet dat…", "Eigenlijk is het andersom".
- **Edit:** Hook = the contradiction; payoff = the reason.
- **Risk:** Health claims: keep the speaker's wording, add none.

### 3. `question` – Direct question
- **What:** The clip opens with a question the viewer wants answered.
- **Best for:** Interviews, Q&A, explainers.
- **Look for:** A host question followed by a substantial answer within ~20 s.
- **Edit:** Start on the question; cut long preambles; the answer must land before the end.
- **Risk:** Weak if the answer is vague. Check the answer's strength, not just the question.

### 4. `curiosity_gap` – Open loop
- **What:** Opens a gap ("Dit is waarom…", "Wat niemand je vertelt over…") that the clip closes.
- **Best for:** Stories, reveals, explainers. Strong for completion rate.
- **Look for:** Sentences that announce something before explaining it.
- **Edit:** Keep the announcement; trim the path to the reveal; reveal in the last third.
- **Risk:** The reveal must be in the clip.

### 5. `cold_open_peak` – Start at the peak
- **What:** Starts in the middle of the highest-energy moment (laughter, raised voice, punchline set-up), context comes after or not at all.
- **Best for:** Funny conversations, heated discussions, reactions.
- **Look for:** Audio signals (`laughter-like`, `loud`) plus transcript energy.
- **Edit:** Begin 0.3–1 s before the peak.
- **Risk:** Context clarity; the score dimension `context_clarity` must stay ≥6.

### 6. `reaction_first` – Reaction first
- **What:** The visible reaction (laughing, shock, silence) is the first thing seen.
- **Best for:** Multi-person podcasts, interviews with a surprising answer.
- **Look for:** Faces + laughter/pause events right after a statement.
- **Edit:** Open on the reaction shot if the source has it; otherwise use `flash_forward`.
- **Risk:** Needs visible faces; check the speaker-tracking crop.

### 7. `flash_forward` – Payoff preview
- **What:** 1–2 s of the payoff (verbatim) shown first, then the clip from the start.
- **Best for:** Stories with a strong ending, funny punchlines.
- **Edit:** Max 2.5 s preview, verbatim audio, a visible transition (e.g. quick rewind effect); the full moment follows unchanged.
- **Risk:** The only technique that reorders footage. Allowed only when the preview does not change the meaning, and never for statements about people, health or brands. Requires `allow_flash_forward` in the rulebook settings (default off).

### 8. `story_open` – In medias res story
- **What:** Opens mid-story with a concrete scene ("Ik stond om vijf uur 's ochtends bij de sportschool en…").
- **Best for:** Personal anecdotes. Strong for retention and rewatches.
- **Look for:** Past-tense narrative with a concrete time/place/person.
- **Edit:** Start on the first concrete detail; end on the twist or lesson.

### 9. `number_list` – Numbered promise
- **What:** "Drie fouten die…", "Twee dingen die je moet weten".
- **Best for:** Tips and education. Drives saves.
- **Look for:** Enumerations in the transcript.
- **Edit:** Hook = the promise; all items must be in the clip (or only promise the number that is in it).
- **Risk:** Do not promise three if the clip has two.

### 10. `direct_address` – Speaks to the viewer
- **What:** "Als jij elke dag traint…", "Ken je dat?"
- **Best for:** Relatable topics; drives shares ("this is you").
- **Look for:** Second-person sentences ("je", "jij") early in a passage.

### 11. `confession` – Revelation / confession
- **What:** The speaker reveals something personal or behind-the-scenes.
- **Best for:** Interviews with known people, emotional moments.
- **Look for:** "Ik heb nooit verteld…", "Eerlijk gezegd…".
- **Risk:** Respect context and tone; no sensationalising titles.

### 12. `conflict` – Disagreement
- **What:** Two speakers disagree; viewers take sides.
- **Best for:** Debates, multi-host podcasts. Drives comments.
- **Look for:** Interruptions, "nee, maar…", raised energy.
- **Risk:** Clip Army: never portray the brand/creator negatively, no rage bait. Keep it good-natured.

### 13. `surprising_fact` – Surprising fact or number
- **What:** A concrete fact or number that surprises.
- **Best for:** Educational content; drives shares and saves.
- **Look for:** Numbers, percentages, "wist je dat".
- **Risk:** Quote the speaker; don't add a number of our own.

### 14. `relatable_pain` – Recognisable problem
- **What:** Names a frustration the target viewer knows ("Je traint keihard en je ziet niks gebeuren").
- **Best for:** Fitness, work, relationships. Drives shares and comments.

### 15. `punchline` – Joke lands early
- **What:** Short set-up, punchline within 5 s, then a second laugh.
- **Best for:** Comedy podcasts. Drives rewatches.
- **Edit:** Very tight cut; keep the laughter after the punchline.

## Choosing a hook type

| Content | First choice | Second choice |
| --- | --- | --- |
| Expert advice, health, sport | `contrarian` | `bold_claim`, `number_list` |
| Funny conversation | `cold_open_peak` | `punchline`, `reaction_first` |
| Personal story | `story_open` | `curiosity_gap`, `flash_forward` |
| Interview with a known person | `confession` | `question` |
| Debate | `conflict` | `bold_claim` |
| Explainer | `curiosity_gap` | `question`, `surprising_fact` |

These are starting priors. The growth engine replaces them with measured performance per hook type per platform once each type has at least 10 published clips (see [SOCIAL_MEDIA_TESTING_PLAN.md](SOCIAL_MEDIA_TESTING_PLAN.md)).

## Endings and replay value

| Ending | Use |
| --- | --- |
| Payoff line, then cut within 0.5 s | Default. No outro, no end screen (Clip Army forbids CapCut end screens). |
| Laughter tail (1–2 s) | Comedy; supports rewatch. |
| Loop ending | The last sentence leads naturally back to the first frame. Rare in podcasts; use when it happens. |
| Open question to viewer | Only if the speaker actually asks it. |

## Sources

- TikTok ad guidance via [dev.to summary](https://dev.to/bulkdl/hook-engineering-the-science-of-the-first-3-seconds-in-short-form-video-2026-2jp9): >63% of highest-CTR ads show the key message in the first 3 s (ads, correlational). [R, weak]
- [OSF preprint on 46,605 TikTok hooks](https://sciety.org/articles/activity/10.31235/osf.io/rj2mz_v1) (emotional vs. informational hooks across categories). [R]
- [Klap: podcast clips for TikTok](https://klap.app/blog/podcast-clips-for-tiktok) – start at the peak, context after. [I]
- [OpusClip hook formulas](https://www.opus.pro/blog/tiktok-hook-formulas). [I]
- Clip Army general rules and campaign briefing (Sportpoeder, Dec 2026) for the ground rules.

All "works best for" statements are industry observations or our hypotheses until our own data confirms them.
