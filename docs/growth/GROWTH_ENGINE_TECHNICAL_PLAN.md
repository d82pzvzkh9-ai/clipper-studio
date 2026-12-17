# Growth Engine technical plan

_Version 1, 17 December 2026. Turns the research in this folder into Clipper Studio features._

## 1. What exists today (before the Growth Engine)

| Area | Existing code | Gap |
| --- | --- | --- |
| Publishing | `publish.start` / `publish.poll` / `publish.package` jobs; TikTok, Instagram, YouTube clients | Publishes immediately after compliance. No schedule, no time zone, no daily caps. Manual posting (the reality until TikTok/YouTube app audits pass) leaves no trace of when or where a clip was posted. |
| Metrics | `maintenance.metrics_poll` hourly → `MetricSnapshot` (views, likes, comments, shares, saves, avg watch, completion) | No fixed-age comparison (24 h / 72 h / 7 d). No manual entry for metrics only visible in the apps (TikTok retention, YouTube viewed-vs-swiped). |
| Learning | `services/learning.py`: performance index, category bonus, score-weight nudges, insight text into the moment prompt | Not per platform, no time/hook/duration dimensions, no uncertainty, no minimum-evidence decision rule. |
| Moments | Scan + judge with Claude; `hook` text stored | No hook *type*; no hook library in the prompt. |
| Frontend | Analytics page (by platform, by category, top clips) | No schedule view, no experiments, no insights. |

## 2. Architecture

```
            ┌───────────────────────── app/growth/ ─────────────────────────┐
            │ config.py      growth settings (time zone, schedule, caps)     │
            │ hooks.py       hook library IDs + prompt text                  │
            │ scheduler.py   next free slot per platform (+ exploration)     │
            │ analytics.py   rows per publication, fixed-age metrics,        │
            │                normalised growth score, platform comparison    │
            │ stats.py       arm statistics, Bayesian P(best), sample rules  │
            │ analyst.py     findings + recommendations (+ optional Claude)  │
            │ optimizer.py   hook priors, schedule proposals, decisions log  │
            └────────────────────────────────────────────────────────────────┘
 clip.compliance ──▶ scheduler.reserve() ──▶ Publication(status=scheduled, scheduled_for)
                                         └─▶ publish.start / publish.package (delayed job)
 maintenance.metrics_poll (hourly) ──▶ MetricSnapshot(source=api)
 POST /api/growth/publications/{id}/metrics ──▶ MetricSnapshot(source=manual)
 maintenance.growth_analyze (daily) ──▶ analyst + optimizer ──▶ growth:insights, growth_decisions
 source.analyze ──▶ moment prompt gets hook library + hook priors; Moment.hook_type stored
```

## 3. Data model changes (migration `growth_engine_v1`)

| Table | Change | Purpose |
| --- | --- | --- |
| `publications` | `scheduled_for timestamptz null` | Planned posting moment (UTC). |
| `publications` | `growth json default {}` | Window id, local weekday/hour, experiment arms, follower count at publish, `manual` flag, `explore` flag. |
| `moments` | `hook_type varchar(40) null` | Hook library ID chosen by the judge. |
| `metric_snapshots` | `source varchar(20) default 'api'` | `api` or `manual`. Manual extras in `extra`: `viewed_rate`, `avg_view_pct`, `reach`, `follows`, `profile_visits`. |
| new `growth_decisions` | id, created_at, kind, platform, status (proposed/applied/rejected), change json, evidence json | Audit trail of every strategy change with its evidence. |

Growth settings live in the existing `settings` table under `growth:config` (no schema change).

## 4. Components

### A. Smart Publishing Scheduler (`scheduler.py`)

- Weekly schedule per platform in local time (default from [PLATFORM_POSTING_STRATEGY.md](PLATFORM_POSTING_STRATEGY.md)), converted with `zoneinfo` so DST is handled.
- `reserve(db, clip, platform, mode)` finds the earliest free slot that respects: lead time (≥10 min), daily cap, minimum gap per platform, user availability minus the Clip Army submission window (3 h), campaign end date. Creates the `Publication` in status `scheduled` and enqueues the publish job with a delay.
- Exploration: a configurable share of slots (default 20%) moves to a non-default window, chosen by Thompson sampling on window performance. Flagged `growth.explore = true`.
- `recommend(db)` returns the per-platform plan for the next 7 days and the recommended clips per day (configured value, reduced when the queue of ready clips is too small — never filler).
- Manual posting: `package` publications get a planned time too; the user marks them as posted (URL + time) and they enter analytics like API posts.

### B. Clip Performance Analytics (`analytics.py`)

- One row per publication with features (platform, campaign, hook type, category, duration bucket, window, weekday, explore flag, moment score) and metrics at 24 h, 72 h, 7 d and latest.
- Derived: engagement rate, share rate, retention (completion, else avg watch / duration, else manual avg % viewed), viewed-vs-swiped (manual).
- Growth score: weighted z-scores of log views, retention and share rate, normalised within campaign and platform (fallback: platform), as defined in [SOCIAL_MEDIA_TESTING_PLAN.md](SOCIAL_MEDIA_TESTING_PLAN.md).
- Platform comparison: medians and per-clip cross-platform view of the same clip.

### C. AI Growth Analyst (`analyst.py`)

- Deterministic findings first: top/bottom clips per platform, weak hooks (viewed-vs-swiped < 60%, or retention in the bottom quartile), arm statistics per variable with labels `early signal` / `confident`, data still needed.
- Optional narrative by Claude (fast model) on the findings table only, never on raw guesses; skipped when no API key. The narrative may not state anything not in the table.

### D. Continuous Optimisation (`optimizer.py`)

- **Hook priors:** per platform, Thompson sampling over hook types → prompt text for the moment finder ("prefer X, try Y") and a bounded score bonus (±0.5) once the decision rule is met.
- **Schedule:** if a default window loses with P ≥ 0.9 and n ≥ 15 per arm, propose replacing it with the winning window → `growth_decisions` (auto-applied if `auto_apply_schedule` is on).
- **Duration:** same rule for duration buckets → target length hint in the prompt (campaign limits always win).
- **Guardrails:** minimum samples, 10% minimum exploration, decay of old data at follower milestones, no change from a single clip.

## 5. API

| Method | Path | Purpose |
| --- | --- | --- |
| GET / PUT | `/api/growth/config` | Read/update growth settings |
| GET | `/api/growth/schedule` | Upcoming slots and scheduled publications for 7 days, recommended clips/day |
| POST | `/api/clips/{id}/publish` (`when=auto`) | Publish at the next recommended slot |
| POST | `/api/growth/publications/{id}/posted` | Mark a manual (package) post as posted, with URL and time |
| POST | `/api/growth/publications/{id}/metrics` | Enter manual metrics |
| GET | `/api/growth/analytics` | Rows, platform comparison, growth scores |
| GET | `/api/growth/insights` | Latest analyst report; `POST /api/growth/analyze` runs it now |
| GET / POST | `/api/growth/decisions`, `/{id}/apply`, `/{id}/reject` | Review strategy changes |

## 6. Roadmap

| Stage | Content | Status |
| --- | --- | --- |
| 1 | Growth config, scheduler, scheduled publications, manual "posted" registration | This PR |
| 2 | Fixed-age analytics, manual metrics, growth score, platform comparison | This PR |
| 3 | Hook library in the moment prompt + `hook_type`; analyst with arm statistics | This PR |
| 4 | Optimizer: hook priors, schedule proposals, decision log, daily job | This PR |
| 5 | Growth page in the dashboard | This PR |
| 6 | YouTube Analytics API (avg % viewed, retention curve) with extra OAuth scope | Next |
| 7 | A/B arms for subtitle style, title style, silence trimming (needs render options) | Next |
| 8 | Competitor observation log; Instagram Trial Reels flow (once the API supports it) | Later |
| 9 | Screenshot upload for manual metrics (Claude reads TikTok/YouTube Studio screenshots) | Later |

## 7. Testing

Unit tests with a fixed clock and in-memory data for: slot finding (caps, gaps, DST, availability, campaign end), exploration rate, fixed-age snapshot selection, growth score normalisation, arm statistics and the decision rule, optimizer proposals, API endpoints (config, schedule, manual posted/metrics, analytics, insights). No AI calls in tests.
