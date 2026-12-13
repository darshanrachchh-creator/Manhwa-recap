# Manhwa Recap Automation

Fully automated long-form manhwa recap channel: chapters in, finished multi-hour YouTube recap out.

**Step-by-step guide to the whole workflow: [docs/WORKFLOW.md](docs/WORKFLOW.md)**

```
 n8n (schedule, monitor, notify)
   │  POST /jobs {"command":"run"}            ┌───────────────── worker (Python) ─────────────────┐
   └────────────────────────────────────────► │ 1 download manhwa chapters + matching novel text   │
        poll /jobs/{id} every 10 min          │ 2 cut webtoon strips into panels                   │
   ◄──────────────────────────────────────────│ 3 Claude writes dense recap narration per chapter, │
   Discord: "episode ready" / "failed"        │   looking at every panel, + cold open, title, tags │
                                              │ 4 voice-over (Edge/Kokoro free, or ElevenLabs)     │
                                              │ 5 1080p video: full-height panels over smeared blur│
                                              │ 6 thumbnail: yellow CAPS labels + arrows           │
                                              │ 7 upload to YouTube (+ playlist, scheduled publish)│
                                              └────────────────────────────────────────────────────┘
```

## The format it produces

Modelled on the format of the big long-form recap channels (studied from a top channel's videos):

| | |
|---|---|
| Length | One video recaps a long run of chapters: 50–100 chapters gives 2–8 hours |
| Opening | 45–60 s teaser cold open, each line over the panel it describes, raising questions without spoiling, ending "To understand all this, let's go back to the beginning." |
| Narration | Fast, present tense, step by step: one line per panel, read while that panel is on screen (~1,300 words per chapter). Reveals land on the panel that shows them, never earlier; each chapter ends on its cliffhanger |
| Visuals | 1080p30, the panel at full height (tall panels scroll, others slowly pan) over a heavily blurred, stretched copy of itself; no on-screen text; quiet music bed |
| Title | `[underdog setup], [twist] and [payoff]!` with CAPS power words, ending `- Manhwa Recap` |
| Thumbnail | Striking character panel, saturated, big yellow CAPS labels with black outline and arrows (`F-RANK HUNTER` → ← `SS-RANK HUNTER`) |
| Description | `Manhwa name / Chapter summary: 1 ~ 88 / Channel Tags / hashtags` |

Set `style: cinematic` in `config.yaml` instead for subtitles, colour grade, light leaks, sparkles,
vignette and film grain.

It copies the *format*, not anyone's channel: use your own channel name, branding and voice.

## Quick start (Docker, recommended: any PC or VPS)

1. Install Docker Desktop (Windows/Mac) or Docker Engine (Linux).
2. Configure:
   ```bash
   cp .env.example .env                    # add ANTHROPIC_API_KEY, WORKER_TOKEN, DISCORD_WEBHOOK_URL
   cp config.example.yaml config.yaml      # add your series (see below)
   ```
3. YouTube login, once, on a computer with a browser (see "YouTube setup"). This creates
   `secrets/youtube_token.json`.
4. Start everything:
   ```bash
   docker compose up -d --build
   ```
5. Open n8n at http://localhost:5678, create the owner account, then **Workflows → Import from
   File → `n8n/manhwa-recap-workflow.json`**. Click **Execute workflow** to run once now, or toggle
   it **Active** for a new episode every day at 06:00.

Check the first episode before going fully automatic: set `youtube.privacy: private`, run once, watch
the video in `workspace/<series>/episodes/ep_001/`, then switch to `public`.

## Without Docker

Needs Python 3.10+ and ffmpeg.
```bash
python -m venv .venv && source .venv/bin/activate     # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python -m recap make --dry-run    # free preview: real panels, placeholder voice, no API calls
python -m recap make              # build the next episode
python -m recap upload            # upload finished episodes
python -m recap run               # make + upload (what the schedule calls)
python -m recap make --episode 1   # rebuild an existing episode (delete video.mp4 / script.json first to redo them)
python -m recap status
uvicorn recap.server:app --port 8000    # the API n8n talks to
```

## Recap any manhwa

```bash
python -m recap add "doom breaker"            # or paste any webtoons.com series/episode link
python -m recap make --series doom-breaker    # first episode
```

`add` finds the series on the official WEBTOON site, reads its whole episode list, and writes the
config entry. It also tells you how many chapters can be read on the website: completed series often
keep only their first episodes there (the rest are app-only), so check before you build a channel on
one (app-only and paid chapters are never downloaded). Chapters are mapped to real episodes, so prologues, notices and hiatus posts never shift the
numbering. Ongoing series wait for `min_chapters_per_episode` new chapters before the next video.

What keeps every series accurate and in sync, whatever its art style or writer:

| Step | What it does |
|---|---|
| Slicing | Panels are cut at white, black or the series' own gutter colour; very tall panels are split into readable parts |
| Speech bubbles | Every panel's dialogue is read (OCR) and given to the writer, so names and who-said-what are exact |
| One beat per panel | The writer narrates panel by panel; any line that still covers more than two panels is split into its sentences, each over its own panel |
| Canon check | `api`/`ollama`: a second pass compares every line with its panels and bubbles and rewrites anything invented or told too early. `session`: the brief ends with the same checklist |
| Suspense | Reveals land on the panel that shows them; chapters end on their cliffhangers |

Chapters you already have (folders of images, PDF, CBZ/ZIP or EPUB, one chapter each) come in with
`python -m recap import --series <slug> "path/to/downloads"`, numbered from their names
("Chapter 12", "ep_012") with pages in natural order; set `manhwa.source: local` for that series.

`writer_notes` in the series entry fixes name spellings and terms; `tts.pronunciations` fixes how
the voice says them.

## Adding a series by hand (`config.yaml`)

| Field | What to put |
|---|---|
| `manhwa.chapter_url` | Chapter page URL with `{n}` for the chapter number |
| `manhwa.image_selector` | CSS selector for the page images: right-click a panel → Inspect, e.g. `div.reading-content img` |
| `use_browser: true` | For sites that load images with JavaScript (also `pip install playwright && playwright install chromium`) |
| `novel.*` | Same for novel chapters, or `source: none` to narrate from the panels alone |
| `manhwa_chapters_per_episode` | Chapters per video. 60 ≈ 6 hours. Smaller runs (10–20) work too |
| `novel_chapters_per_episode` | Novel chapters covering the same events (novels run ~2–3× the chapter count). The pipeline maps them onto manhwa chapters proportionally |
| `writer_notes` | Character name spellings, terms, tone |

Working example (official WEBTOON, tested):

```yaml
    manhwa:
      source: web
      chapter_url: "https://www.webtoons.com/en/fantasy/the-greatest-estate-developer/episode-{n}/viewer?title_no=3596&episode_no={n}"
      image_selector: "#_imageList img"
      headers: {Referer: "https://www.webtoons.com/"}
```

`source: local` instead of `web` reads image files you have the rights to use (your own work, or a series whose creator gave you permission): `workspace/<slug>/raw/manhwa/ch_0001/*.jpg`
and `workspace/<slug>/raw/novel/ch_0001.txt`.

Music: with `assets/music/` empty, a royalty-free ambient bed (2-minute seamless loop, `music_mood:
dark | epic | hopeful`) is generated once, so there is nothing to license. Put your own tracks in
`assets/music/` to use those instead. Either way the music ducks under the voice and swells in the
pauses. Put a heavy font such as Anton or Bebas Neue in `assets/fonts/` for thumbnails.

## Voices

| `tts.engine` | Cost | Notes |
|---|---|---|
| `edge` | free | Microsoft neural voices, needs internet. `voice: en-US-AndrewNeural`, `rate: "+20%"` |
| `kokoro` | free | Open-source neural voice, fully offline, about 4x faster than real time on a CPU. Downloads ~350 MB of model files once. `kokoro_voice: am_michael` |
| `elevenlabs` | paid | Most natural. `ELEVENLABS_API_KEY` in `.env`, `elevenlabs_voice_id` in config |

Free ways to make the narration sound better, all in `tts:`:

- **Blend voices** (kokoro): `kokoro_voice: "am_michael*0.6 + am_fenrir*0.4"` makes a voice nobody else
  has. `samples/voice_comparison.zip` has the same hook read by 7 options.
- **Pacing**: `sentence_pause`, `clause_pause`, and `dramatic_pause` after lines ending in `?`, `!` or `...`.
- **Pronunciation**: `pronunciations: {Lloyd: Loyd}` for names the voice gets wrong. Abbreviations
  (Mr., vs., %), digit separators and ALL-CAPS words are cleaned up before speaking.
- **Voice mastering** (`video.voice_master: true`): a broadcast chain of EQ (warmth plus presence),
  de-esser and compressor, then the mix is levelled to -14 LUFS (YouTube's loudness target).

ElevenLabs is the step up when you want it. The free plan (10,000 characters a month) covers about
nine minutes, less than one chapter, so it suits trying voices rather than whole episodes.

## YouTube setup (one time)

1. https://console.cloud.google.com → new project → enable **YouTube Data API v3**.
2. **OAuth consent screen**: External, add your Google account as a test user.
3. **Credentials → Create OAuth client ID → Desktop app**, download the JSON to `secrets/client_secret.json`.
4. On a computer with a browser: `pip install -r requirements.txt` then `python -m recap auth-youtube`,
   pick the channel. Copy the resulting `secrets/youtube_token.json` to the server if needed.

Limits to know:
- Videos over 15 minutes need a **phone-verified** channel; the maximum is 12 hours.
- Until Google approves your project in the YouTube API audit, API uploads are locked to private.
  Submit the "YouTube API Services – Audit and Quota Extension" form once things work.
- Default API quota allows about 6 uploads per day: plenty here.

## Costs and timings for a 60-chapter (~6 hour) video

| Step | Time (4-core machine) | Cost |
|---|---|---|
| Download + panels | 10–30 min | free |
| Claude script (vision) | 30–60 min | ≈ $12–18 with Opus 5.5, about half with `model: claude-sonnet-5-5` |
| Voice | 20–40 min | free with `edge` (online) or `kokoro` (offline, runs on your CPU); ElevenLabs paid |
| Render | 1–2 h | free |
| Upload (~3–5 GB) | depends on your upload speed | free |

Every step saves its output and is skipped on re-run, so a crash or reboot just resumes. To redo a
step for an episode, delete its file (`script.json`, `audio/`, `clips/`, `video.mp4`) and run again.

## n8n workflow

`n8n/manhwa-recap-workflow.json`: Schedule (daily 06:00) or manual → `POST /jobs` → wait 10 min →
`GET /jobs/{id}` → loop until finished → Discord message with the new video link, or the last log
lines if it failed. The API refuses to start a duplicate job while one is still running, so a long
render never stacks up.

Worker API (all calls need `Authorization: Bearer $WORKER_TOKEN`):

| Call | |
|---|---|
| `POST /jobs` `{"command": "run" \| "make" \| "upload", "series": "slug" \| null, "dry_run": false}` | queue a job |
| `GET /jobs/{id}` | `queued` / `running` / `succeeded` / `needs_script` / `failed`, log tail, episode list |
| `GET /jobs` | recent jobs |
| `GET /series` | progress and uploaded links per series |
| `GET /health` | liveness |

## Novel sync: panels and novel lined up

When a series has a novel source, every manhwa chapter is lined up with the novel before the script
is written. The speech bubbles are read with OCR (offline, free), found in the novel by fuzzy
matching, and the best in-order path through the novel is kept. Panels with no text are placed
between their neighbours. The writer then gets, for every panel, its bubble text and the exact
novel passage it adapts, so the narration matches what is on screen and can add the inner thoughts
and explanations the webtoon leaves out. Results are cached in `panels/ch_NNNN/novel_sync.json`.

The narration always retells the novel in its own words. Reading the novel out word for word would
republish the author's text: that brings copyright strikes and is the "reused content" YouTube
demonetises. Use a novel you have access to legitimately, for example `source: local` with your
own copies in `workspace/<slug>/raw/novel/ch_0001.txt`.

Script writers, by cost:

| `claude.mode` | Cost | Quality | Notes |
|---|---|---|---|
| `ollama` | free | good with novel sync | open model on your PC: install ollama.com, `ollama pull qwen2.5:7b` |
| `session` | your Claude plan | very good | a Claude session follows `SCRIPT_BRIEF.md` (see below) |
| `api` | paid per video | best | `ANTHROPIC_API_KEY` |

## SEO and Shorts

Every episode's `metadata.json` (what gets uploaded) has the series name added to the title when it
fits, a description that opens with the series name and chapters, chapter timestamps, and tags
built from the series name, `aliases` and character names. Each episode also gets 3 vertical
Shorts in `ep_NNN/shorts/` (the hook plus two story moments, big captions above the Shorts UI),
uploaded one a day after the long video with a link to it. Settings: `shorts:` in config.

Which manhwa to start with, and the plan to reach monetisation before YouTube doubles the
watch-hour requirement on 1 February 2027: `docs/channel-launch-plan.md`.

## Free script writing with Claude connectors (no API key)

With `claude.mode: session` the pipeline downloads and slices the chapters, then stops with exit code
3 (`needs_script` in the API, a "waiting for script" message on Discord) and writes
`workspace/<slug>/episodes/ep_NNN/SCRIPT_BRIEF.md`. That brief holds the style rules, the JSON format,
and every panel path in order. Any Claude session on your existing Claude plan can then read the panels,
write `script.json`, and run the `make --episode N` command printed at the bottom. The script is
checked on load: out-of-range panels are dropped, and the YouTube description is filled in.

To run this every day without you, use a Claude Code scheduled task (claude.ai/code, cloud
environment with this repository). The prompt it needs is in `docs/scheduled-task-prompt.md`. Each
run makes the next episode, writes the script itself, renders, uploads if YouTube is on, and emails
you the result through the Gmail connector.

## Copyright

Recap channels live with Content ID claims and strikes; three strikes ends a channel. The narration
is written as original commentary rather than copied from the novel, which helps, but the panels are
the rights holders' artwork. Downloading from unofficial scan or novel sites is your legal risk.
Credit the creators (the description footer does), and prefer series whose rights holders tolerate recaps.

## Layout

```
recap/            scraper, slicer, scriptwriter (Claude), tts, render, fx, thumbnail, uploader, pipeline, server (API)
n8n/              importable n8n workflow
config.example.yaml   .env.example   Dockerfile   docker-compose.yml
workspace/        (created) downloads, panels, episodes/ep_###/{script.json, video.mp4, thumbnail.jpg, metadata.json}
```
