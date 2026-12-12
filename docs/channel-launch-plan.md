# Channel launch plan: which manhwa, SEO, and the fastest route to monetisation

Researched 12 December 2026.

## 1. The deadline that matters

YouTube raises the Partner Program (YPP) entry bar on **1 February 2027**:

| | Until 31 Jan 2027 | From 1 Feb 2027 |
|---|---|---|
| Subscribers | 1,000 | 1,000 |
| Long-form route | 4,000 public watch hours (last 12 months) | **8,000** watch hours (last 365 days) |
| Shorts route | 10M Shorts views (last 90 days) | **20M** Shorts views (last 90 days) |

Channels already in YPP keep their status. So the goal is to **hit 1,000 subs and 4,000 hours and
apply before 1 February** (seven weeks). If that slips, 8,000 hours is still very reachable with
this format, because one long recap that takes off brings in thousands of hours on its own.

Why long recaps are the right vehicle: 4,000 hours = 24,000 views at an average of 10 minutes
watched. The top recap videos found today are 2 to 8 hours long with 100K to 1.7M views, so a
single moderate hit (say 40K views at 12 minutes average) is 8,000 hours.

Shorts views do **not** count toward watch hours, but Shorts are the fastest subscriber engine,
which the 1,000-sub bar needs. The pipeline now cuts 3 Shorts per episode and schedules one a day.

## 2. Which manhwa

Method: Webtoons demand (subscribers and views, read from each series page) against YouTube supply
(how many 30+ minute recaps a search for "<title> manhwa recap" returns, and how many views they get).
The YouTube figures are a rough signal: recap titles rarely name the series, and YouTube blocked the
per-video checks, so some results may be recaps of a different manhwa.

| Series (Webtoons, English) | Webtoons subs | Webtoons views | YouTube long-recap views (top) | Read |
|---|---|---|---|---|
| **The Greatest Estate Developer** | 1.6M | 280M | 802K, 612K, 332K | Completed series, unique comedy/engineering angle, pipeline already built and tested on it |
| **Villain to Kill** | 1.4M | 139M | 267K, 253K, 181K | Big audience, no runaway recap yet: room to own it |
| **Doom Breaker** | 1.3M | 97M | 998K, 712K, 566K | Regression power fantasy, proven million-view demand |
| **I'm the Max-Level Newbie** | 1.0M | 65M | 1.2M, 1.1M, 1.0M (median 146K) | Strongest per-video demand in the sample |
| **The Lazy Lord Masters the Sword** | 0.84M | 92M | 1.4M, 1.4M, 436K | Lazy-genius trope, does very well in recaps |
| The World After the Fall | 1.3M | 117M | 447K, 364K | Good backup |
| Surviving the Game as a Barbarian | 0.62M | 68M | 431K, 198K | Hit novel, growing webtoon |
| Avoid at launch: Omniscient Reader, Lookism, Eleceed, Weak Hero, Viral Hit, Teenage Mercenary | 2-4.5M | huge | many 1M+ recaps by big channels | Saturated; a new channel will not rank |

**Launch line-up:**
> **Update (Dec 2026):** the WEBTOON website now shows only TGED episodes 1 to 7 (the series is
> completed and the rest are app-only), so the pipeline cannot download past chapter 7. Lead with
> **Doom Breaker** (102 chapters free on the site, ongoing) or **Villain to Kill** (259, ongoing)
> instead; `python -m recap add "name"` shows how many chapters any series has before you commit.

1. **The Greatest Estate Developer** (only chapters 1-7 are on the website now: see the update above).
2. **Doom Breaker** (proven million-view demand).
3. **Villain to Kill** (large audience, weak competition).

Keep I'm the Max-Level Newbie and The Lazy Lord Masters the Sword next in line. Rotating three
series reaches three audiences with the daily Shorts while the long videos alternate.

Add them to `config.yaml` with the same WEBTOON source block as the tested example: open the series
on webtoons.com, copy `title_no` and the URL slug into `chapter_url`.

## 3. Seven-week schedule (to 31 January)

| Week | Long videos | Shorts | Other |
|---|---|---|---|
| 1 (now) | TGED part 1 (ch 1 to ~40, 2-3 h) | 1/day | Create channel, banner, profile, About text with the keywords; verify the phone number (custom thumbnails, >15 min uploads) |
| 2 | Doom Breaker part 1; Villain to Kill part 1 | 1/day | Playlists per series; pin a comment linking the next part |
| 3-6 | 2 per week, alternating series (next parts) | 1/day | End screens to the next part; reply to comments in the first hour |
| 7 | 2 | 1/day | Check YouTube Studio: apply the day the bar is met |

Two long videos a week is deliberate: YouTube's November 2026 crackdown hit recap channels for
"mass-produced / repetitive" uploads. Quality and variety beat volume.

## 4. SEO now automated in the pipeline

- **Title**: the hook formula the big channels use, shortened to 45-65 characters so the series name
  fits after it (`... | Greatest Estate Developer`). People search by series name; new channels get
  almost no browse traffic, so search is where the first views come from.
- **Description**: first line names the series and the chapters (this is what search shows), then
  2 sentences of hook, alternative names (`aliases` in config), **chapter timestamps** (key moments
  in Google and YouTube search, plus better retention), then the channel tag block and hashtags.
- **Tags**: series name with recap / manhwa / explained / summary / webtoon / spoilers variants,
  character names, genre tropes.
- **Shorts**: 3 per episode, 1080x1920, big yellow captions placed above the Shorts buttons, titles
  written to stop the scroll, each linking the full recap; scheduled one a day.
- **Thumbnail**: the before/after label style of the reference channel.

Manual, once: channel keywords and description, playlist per series (`playlist_id` in config),
default upload end screen.

## 5. Keeping monetisation once you get it

Recap channels are monetisable, but YouTube reviews them for "reused" and "inauthentic /
mass-produced" content. The pipeline already works in your favour: every script is original
narration (never copied text), with explanation of the power systems and, now, regular original
commentary lines. To stay safe:

- Do not mass-upload. 2-3 long videos a week, each a different arc or series.
- Watch the first minutes of every video before it goes public (set `youtube.publish_time` to
  schedule, or `privacy: private`, and review).
- Keep thumbnails and titles distinct per video.
- Copyright: panels belong to their publishers and recap channels can get claims. Credit the series
  in every description (done automatically) and do not upload raw chapter scans.

## Sources

- [YouTube blog: YPP updates for 2027](https://blog.youtube/news-and-events/youtube-partner-program-updates-2027-new-opportunities-earn/)
- [TechCrunch: YouTube now requires twice as many watch hours](https://techcrunch.com/2026/08/10/youtube-now-requires-creators-to-have-twice-as-many-watch-hours-to-start-earning-money/)
- [Notebookcheck: the 8,000-hour rule](https://www.notebookcheck.net/YouTube-s-8-000-hour-rule-also-has-a-catch-for-existing-channels.1366446.0.html)
- [Kotaku: Shorts revenue change](https://kotaku.com/youtube-partner-program-monetization-change-youtube-shorts-ad-revenue-2000723397)
- [YouTube Partner Program overview & eligibility](https://support.google.com/youtube/answer/72851?rd=1)
- [ytgrowth: YouTube AI demonetization 2026](https://ytgrowth.io/blog/youtube-ai-policy)
- [i10x: YouTube demonetized AI channels, what its replies show](https://i10x.ai/news/youtube-demonetized-ai-channels-appeal-deadlines-2027-rules)
- Webtoons series pages (webtoons.com) and YouTube search results, collected 12 December 2026
