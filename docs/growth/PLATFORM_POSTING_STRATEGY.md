# Platform posting strategy

_Research date: 17 December 2026. All times are **Europe/Amsterdam** (CET, UTC+1; CEST, UTC+2 from the last Sunday of March to the last Sunday of October). Labels as in [VIRAL_GROWTH_RESEARCH.md](VIRAL_GROWTH_RESEARCH.md): [V] verified platform info, [R] research finding, [I] industry recommendation, [H] our hypothesis._

## 1. Upload times

### What the studies say

| Study | Platform | Sample | Best times reported | Label |
| --- | --- | --- | --- | --- |
| [Buffer (2026)](https://buffer.com/de/resources/beste-zeit-tiktok-posten) | TikTok | 7.1 M posts | Sunday 09:00, Monday 13:00, Sunday 13:00; evening window 18:00–23:00 | [R] |
| [Sprout Social (Oct 2025)](https://www.hypebot.com/the-best-times-to-post-on-social-media-2025/) | TikTok | ~2 bn engagements, 307 k profiles | Wednesday best day; 14:00–17:00 (reported in US Eastern) | [R] |
| Sprout Social (Oct 2025) | Instagram | same | Monday–Thursday, 10:00–15:00 (US Eastern) | [R] |
| [SocialPilot](https://www.socialpilot.co/?p=553523) | Instagram Reels | 50 k accounts | Monday–Thursday, 08:00–12:00 | [I] |
| [Adobe](https://www.adobe.com/express/learn/blog/best-times-to-post-instagram-reels) | Instagram Reels | not stated | Most likes on Saturday | [I] |
| [Sprout Social (Oct 2025)](https://sproutsocial.com/insights/intermediate/page/8) | YouTube | same | Monday–Thursday, 13:00 (alt. 10:00) US Eastern | [R] |

### Critical reading

- **The studies disagree on the best day.** Buffer finds Sunday strongest on TikTok; Sprout finds Wednesday. Both are averages over hundreds of thousands of accounts with different audiences. The disagreement itself is the finding: the day of the week is a weak effect compared to content quality. [R]
- **They are US-centred.** Sprout reports in US Eastern time; Buffer in each account's local time but with a mostly US/UK customer base. 14:00 Eastern is 20:00 in Amsterdam. Copying "post at 14:00" would put Dutch clips in a mid-afternoon dip. [H]
- **No public hourly usage data for the Netherlands exists.** Newcom's annual survey measures users per platform, not hours ([Newcom 2025](https://www.dutchitchannel.nl/research/591047/minder-maar-intensiever-gebruik-van-social-media)). Our Dutch windows below are a hypothesis based on daily rhythm (commute, lunch, evening at home, later on weekends).
- **Timing matters more once an account has followers.** TikTok says follower count is not a direct ranking factor [V], so a new account's first viewers are a test group chosen by the algorithm. On Instagram, followers are the first viewers ("connected reach") and likes from them matter more [V], so timing to follower activity matters more there.
- **Shorts have a long tail.** Shorts often keep collecting views for days or weeks [I], so posting time is least important on YouTube.
- **Each platform shows your own audience's active hours** once you have enough followers: TikTok Studio (Followers → activity), Instagram Insights (Most active times), YouTube Studio (When your viewers are on YouTube). From ~1,000 followers these beat any study. [V]

### Dutch starting windows [H]

| Window | Hours (Europe/Amsterdam) | Rationale |
| --- | --- | --- |
| Morning commute | 07:30–08:30 | Train/bike commute, school start |
| Lunch | 12:00–13:30 | Lunch break, matches Buffer's 13:00 peak |
| After school/work | 16:00–18:00 | Commute home |
| Evening prime | 19:00–22:00 | Highest leisure screen time; matches Buffer's 18:00–23:00 |
| Weekend late morning | 10:00–12:00 (Sat/Sun) | Matches Buffer's Sunday 09:00 peak shifted for a later weekend start |

### Recommended weekly schedule, weeks 1–4

Exact start times. Each clip goes to the platforms at different times, which spreads the manual Clip Army submissions (within 3 hours of posting) and lets us compare windows per platform.

| Day | TikTok (2/day) | Instagram Reels (1/day) | YouTube Shorts (1/day) |
| --- | --- | --- | --- |
| Monday | 12:30, 19:30 | 19:00 | 17:30 |
| Tuesday | 12:30, 19:30 | 19:00 | 17:30 |
| Wednesday | 12:30, 19:30 | 19:00 | 17:30 |
| Thursday | 12:30, 19:30 | 19:00 | 17:30 |
| Friday | 12:30, 18:00 | 17:00 | 16:00 |
| Saturday | 11:00, 20:00 | 11:30 | 12:00 |
| Sunday | 10:00, 19:30 | 20:00 | 19:00 |

From week 5 the scheduler keeps ~80% of posts in the best-performing windows and uses ~20% to explore other windows (see the testing plan). After ~1,000 followers on a platform, the platform's own "most active times" chart replaces the default windows as the prior.

**Submission window.** Clip Army requires submission within 3 hours of posting. The scheduler never plans a post later than 3 hours before the end of the user's availability (default: available 08:00–23:00, so the last post is 20:00 unless the user extends it).

## 2. How many clips per day

### Evidence

| Platform | Finding | Label |
| --- | --- | --- |
| TikTok | [Buffer, 11.4 M posts, 150 k accounts](https://buffer.com/resources/how-often-should-you-post-on-tiktok/), fixed-effects (each account vs. itself): versus 1 post/week, 2–5/week gives +17% views per post, 6–10/week +29%, 11+/week +34%. Median views stay ~500 regardless; the gain is in the top posts (top post 31.4× median at 11+/week vs. 7.6× at 1/week). Coverage: [Search Engine Journal](https://www.searchenginejournal.com/study-shows-2-5-weekly-tiktoks-deliver-biggest-view-increase/558641/). | [R] |
| Instagram | [Buffer, 2 M posts, 100 k accounts](https://buffer.com/resources/how-often-to-post-on-instagram/): moving from 1–2 to 3–5 posts/week gives ~12% more reach per post; 6–9 posts/week ≈3.7× the follower growth rate of 1–2/week. Feed posts, not Reels-only. Coverage: [Social Media Today](https://www.socialmediatoday.com/news/study-shows-posting-more-instagram-leads-to-more-reach/757633/). | [R] |
| YouTube Shorts | No comparable public study found. Practical limit: the YouTube Data API's default quota (10,000 units/day, ~1,600 per upload) allows ~6 API uploads per day. | [V] API docs; frequency [H] |
| All | Deleting and re-uploading to "retry" is discouraged by YouTube [V] and forbidden by Clip Army (live ≥30 days). | [V] |

### Quality versus quantity

The Buffer TikTok result says more posts raise the *chance of a breakout*, not the typical clip's views. Each extra post is only worth it if it is a real candidate for a breakout. Mediocre posts also train the platform on a weaker version of the account and, on YouTube and Instagram, raise the risk of looking repetitive or like an aggregator. [H]

**Rule in Clipper Studio:** a clip is only scheduled if its moment score is at or above the campaign quality bar (`MIN_OVERALL`, default 6.5/10) and it passed QC and compliance. If there aren't enough qualifying clips, the scheduler posts fewer, never fillers.

### Recommendations

| | TikTok | Instagram Reels | YouTube Shorts |
| --- | --- | --- | --- |
| **Recommended per day** | 2 | 1 | 1 |
| **Recommended per week** | 14 | 7 | 7 |
| **Ceiling** | 3/day | 2/day | 3/day |
| **Minimum effective** | 4/week (below this, the Buffer data shows little upside) | 3/week | 3/week |
| **Minimum gap between posts** | 3 h | 4 h | 3 h |
| **New account (first 4 weeks)** | 2/day, to find out quickly what lands | 1/day, plus Trial Reels for hook tests | 1/day |
| **Established account** | 2–3/day if quality allows | 1–2/day | 1–2/day |

**Posting clips close together.** No platform says close posting is penalised. But two posts within minutes compete for the same early audience and make timing comparisons impossible. [H] The scheduler enforces the minimum gap above.

**Spreading uploads through the day.** Spreading tests more windows and serves different audience segments. We expect it to help modestly, and we will measure it. [H]

**Supply check.** One 25–60-minute podcast episode typically yields 5–12 clips above the quality bar in Clipper Studio. 14 TikToks per week therefore needs 2–3 episodes or several campaigns per week. Campaign payout caps (e.g. €80 per clip, budget €300) also limit how many clips are worth making for a single campaign.

## 3. Platform-specific optimisation

### TikTok

| Element | Recommendation | Label |
| --- | --- | --- |
| Duration | 20–45 s default for talk clips; up to 60 s if the story needs it. Campaign rule wins (Sportpoeder: 20–60 s). Over 60 s only for strong stories (Creator Rewards needs >1 min but we are paid by Clip Army, not TikTok). | [I]/[H] |
| Opening hook | First spoken line is the hook (see hook library); on-screen title visible from frame 1, top third, inside safe zones. | [I] |
| Captions (subtitles) | Burned-in, word-by-word highlight, 2–4 words per line, Dutch, safe zone above the bottom UI. | [I] + campaign rule |
| Description | Line 1: #ad and brand tag (Clip Army). Line 2: one searchable Dutch sentence with the topic keyword (e.g. "Waarom rust geen herstel is volgens Jay Whey"). | [I] search, [V] rules |
| Hashtags | 3–5 specific ones (#ad + topic + niche), no generic #fyp spam. No official number exists. | [I] |
| Trending sounds | Not for talk clips: speech is the content, added music needs rights, and Clip Army forbids added assets. Original audio only. | campaign rules |
| Retention | Remove pauses >0.6 s, keep the payoff before the end, no outros or end screens. | [I] |
| Disclosure | Turn on the branded-content toggle (`brand_content_toggle`) when posting. | [V] TikTok API |

### Instagram Reels

| Element | Recommendation | Label |
| --- | --- | --- |
| Duration | 15–45 s; up to 90 s for stories. Reels can run to 3 min but shorter clips earn more watch-through. | [V] length; [H] advice |
| Cover image | A frame with the speaker's face + the on-screen title, readable in the 3:4 grid crop (the grid became rectangular in Jan 2025). Clipper Studio already renders a thumbnail; add a 3:4-safe title zone. | [V] grid change; [I] |
| Caption | Line 1: hook sentence + #ad + @brand. Short. Keywords for Instagram search. | [I] |
| Shares and saves | Optimise for sends: relatable moments, "send this to…" is NOT added as fake text, but the moment choice favours shareable topics. Saves: practical tips/lists. | [V] sends matter; [H] |
| Hashtags | 3–5 relevant. Instagram has said hashtags are a minor factor. | [I] |
| Audio | Original audio. | campaign rules |
| Frequency | 1/day; Trial Reels to test a second hook variant without spamming followers. | [V] Trial Reels |
| Profile growth | Clear bio ("Dagelijks de beste podcastmomenten in het Nederlands" style), pinned best 3 Reels, Collab with source creator when the campaign allows. | [I] |
| Originality | Never post a reel that is identical to one already on Instagram; no TikTok watermark. | [V] |

### YouTube Shorts

| Element | Recommendation | Label |
| --- | --- | --- |
| Duration | 20–50 s. Up to 3 min allowed. | [V] length; [H] |
| Title | ≤60 characters, Dutch, keyword first, faithful to the clip ("Rust is géén herstel – Jay Whey"). Titles are used for search and suggested content. | [I] |
| Description | #ad + brand + link to the full episode (useful for the campaign) + 2–3 hashtags (#shorts optional). | [I] |
| Thumbnail | Not selectable for Shorts via the API in the feed; the first frame matters for the shelf. Start on a clear face. | [I] |
| Viewer retention | Same edit rules as TikTok; check average % viewed. | [V] metric |
| Viewed vs. swiped away | The hook metric. Target >60% viewed as a starting benchmark [H]; track per hook type. | [V] metric, [H] target |
| Engagement | Pinned comment with a question related to the clip. | [I] |
| Frequency | 1/day. | [H] |

### What to adapt per platform (never one identical upload everywhere)

| Adapt per platform | Why |
| --- | --- |
| Caption text, hashtags, tag handle (campaign requires different tags per platform) | Rules + search |
| Title (YouTube only) and on-screen title wording | Different search behaviour; avoids identical metadata across platforms |
| Clip length (optional shorter cut for Reels) | Different viewing habits [H] |
| Safe zones for subtitles and title | Different UI overlays per app |
| Upload time | Different audiences and active hours |
| Cover/thumbnail frame | Instagram grid 3:4; YouTube shelf |
| Disclosure mechanics (toggle vs. caption) | Different platform tools |

Kept identical: the moment itself, the meaning of the hook, subtitle accuracy, the disclosure.
