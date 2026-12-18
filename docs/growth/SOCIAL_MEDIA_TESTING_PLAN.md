# Social media testing plan

_Version 1, 17 December 2026. How Clipper Studio learns what works for @clipkoning, and when it is allowed to change strategy._

## 1. Principles

1. **One clip is an anecdote.** A single viral clip never changes a rule. Decisions need a minimum sample and a probability threshold (section 5).
2. **Compare like with like.** Views depend heavily on the campaign, the platform and the account's size at the time. Every comparison is made *within* platform and normalised *within* campaign (section 3).
3. **Measure at a fixed age.** A clip measured after 7 days can't be compared with one measured after 1 day. We compare metrics at fixed ages: 24 h, 72 h, 7 d.
4. **Randomise what we can.** When the engine has two equally good options (e.g. two hook types or two time windows), it picks randomly with a known probability, so differences in results aren't caused by our own choices.
5. **Never break the rules to test.** No deleting/reposting, no duplicate uploads on the same platform, no bought engagement, campaign rules always win.

## 2. What we test

| Variable | Arms (initial) | Unit | How it is assigned |
| --- | --- | --- | --- |
| Upload time window | morning, lunch, afternoon, evening, late evening, weekend morning | publication | Scheduler: 80% best window, 20% exploration (Thompson sampling) |
| Posting frequency | TikTok 1, 2, 3 per day | account-week | Alternate in 2-week blocks (A-B-A-B); requires enough clip supply |
| Clip duration | short (<30 s), medium (30–45 s), long (45–60 s+) | clip | Moment finder proposes; engine nudges the target length |
| Hook type | 15 types from the hook library | clip | Moment finder labels; engine boosts under-tested promising types |
| Subtitle style | current style vs. one alternative (size, highlight colour, words/line) | clip | Random 50/50 when enabled |
| Editing technique | e.g. silence trimming on/off, zoom punch-ins on/off | clip | Random 50/50 when enabled |
| Title/description style | question vs. statement title; keyword-first vs. hook-first caption | publication | Random 50/50 when enabled |

Only **one** experimental variable is randomised per clip at a time (besides upload time, which is always tracked), so effects don't mix.

## 3. Metrics

### Primary metric per platform

| Platform | Primary | Secondary | Available via API? |
| --- | --- | --- | --- |
| TikTok | log(views at 72 h) | shares/view, comments/view | Views, likes, comments, shares: yes (Display API). Watch time, retention, completion: **manual** from TikTok Studio |
| Instagram | log(views at 72 h) | sends(shares)/reach, avg watch time | Views, reach, likes, comments, shares, saves, avg watch time: yes (Insights API) |
| YouTube | log(views at 7 d) | viewed-vs-swiped %, avg % viewed | Views, likes, comments: yes (Data API). Avg view %, retention: YouTube Analytics API (extra scope). Viewed-vs-swiped: **manual** from Studio |

Manual metrics are entered in Clipper Studio per publication (a form, later a screenshot upload). They're optional; tests run on what is available.

### Normalised performance score

For each publication `p` on platform `P` in campaign `C`:

```
z_views(p) = (log10(views_72h(p) + 1) − mean_C,P) / sd_C,P
```

When a campaign has fewer than 5 publications on a platform, the platform-wide mean and SD are used instead. The **growth score** combines:

```
growth_score = 0.5·z_views + 0.25·z_retention + 0.25·z_share_rate
```

Missing components are dropped and the weights renormalised. Log views are used because view counts are heavy-tailed: one 500 k clip shouldn't outweigh fifty normal ones.

### Controlling for account size

Followers grow over time, so later clips have an advantage. Each comparison also includes the **follower count at publish time** (stored on the publication). The analyst compares arms that were active in the same period (interleaved assignment does this automatically) and reports the trend separately.

## 4. Fair comparison rules

- Same platform only. TikTok results never decide Instagram choices.
- Same period: arms must be running at the same time (interleaved), not "January vs. February".
- Same quality band: compare clips with similar moment scores, or include the moment score as a covariate. The analyst reports results both raw and adjusted.
- Exclude clips that were blocked, private, removed or posted outside the scheduler (they're tracked but flagged).
- Exclude clips younger than the measurement age.

## 5. How much data before we change strategy

View counts are noisy. A rough guide for the standard deviation of log10(views) on short-form platforms is 0.5–0.8 (that is, ±3–6× spread) [H, to be measured from our own data in the first month]. With a two-sided test at 80% power, the clips needed **per arm** are:

| Effect we want to detect (in SD of log views) | Roughly | Clips per arm |
| --- | --- | --- |
| 0.8 SD (huge, e.g. 2–3× more views) | | ~25 |
| 0.5 SD (large, ~1.8×) | | ~63 |
| 0.3 SD (moderate, ~1.4×) | | ~175 |

(n ≈ 2·(1.96 + 0.84)² / d²)

Consequences:

- With ~14 TikToks a week, only large effects are detectable within a month. Small differences (10–20%) will stay unknown for months; we accept that.
- **Decision rule (Bayesian):** the engine changes a default only when (a) each arm has ≥ 10 clips (≥ 15 for time windows), and (b) the probability that the arm is better than the current default is ≥ 90% (posterior from a normal model on growth score, or bootstrap of the mean difference).
- **Soft adaptation is allowed earlier.** Thompson sampling shifts *probabilities* gradually from the first data point, but it always keeps at least 10% exploration per arm until the decision rule is met, and it never stops testing entirely.
- **Reset on change.** When the platform changes something big (e.g. a new algorithm announcement), or the account crosses a follower milestone (1 k, 10 k, 100 k), priors are widened (older data weighted down by half).

## 6. Experiment lifecycle in the app

1. **Define**: variable, arms, platform(s), start date, minimum sample, decision rule. Defaults exist for time windows and hook types.
2. **Assign**: the engine assigns an arm at clip or publication creation and stores it on the publication (`growth.arms`).
3. **Measure**: metrics are polled (API) or entered (manual) at 24 h, 72 h, 7 d.
4. **Analyse**: daily job computes per-arm mean, 90% interval, probability of being best, sample count.
5. **Decide**: when the decision rule is met, the analyst proposes the change; the user approves it in the Growth page (automatic for time windows if the user enables auto-apply).
6. **Log**: every change records the evidence (n, effect, probability) so it can be reviewed later.

## 7. Weekly review (human)

Every Monday, the AI Growth Analyst produces a short report: best/worst clips per platform, retention problems (clips with a low viewed-vs-swiped or short average watch time), hook types that are winning or losing, schedule changes made, and which experiments still need data. The user reviews and approves bigger changes.

## 8. Competitor log

Because automated competitor scraping is excluded, the app has a manual "observation" note per competitor clip: account, platform, date, follower count, views, duration, hook type, format notes. These are used only to suggest new experiment arms, never as evidence on their own.
