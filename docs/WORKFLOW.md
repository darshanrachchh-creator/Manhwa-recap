# The whole workflow, start to finish

This guide takes you from a manhwa you want to recap to a video on YouTube.
Every command runs from the repository folder.

```
 ┌─ 1 SOURCE ──────┐  ┌─ 2 PANELS ──────┐  ┌─ 3 SCRIPT ───────────────┐  ┌─ 4 VIDEO ─────────┐  ┌─ 5 PUBLISH ──────┐
 │ WEBTOON free    │  │ cut strips into │  │ Claude reads every panel │  │ voice (Kokoro)    │  │ title, tags,     │
 │ chapters, or    │─►│ panels by gutter│─►│ + bubble text, writes    │─►│ panel clips, blur │─►│ chapters, thumb, │
 │ chapters you    │  │ colour; OCR the │  │ teaser + one line per    │  │ music, −14 LUFS   │  │ 3 Shorts, upload │
 │ bought + sent   │  │ speech bubbles  │  │ panel, then canon check  │  │ 1080p, Shorts     │  │ (private first)  │
 └─────────────────┘  └─────────────────┘  └──────────────────────────┘  └───────────────────┘  └──────────────────┘
   recap add/import     automatic            session mode or API          automatic              recap upload
```

## 0. One-time setup

| Step | Command / action |
|---|---|
| Install | `pip install -r requirements.txt`, plus `ffmpeg` (or `docker compose up -d --build`) |
| Config | `cp config.example.yaml config.yaml` (never commit `config.yaml`, `.env` or `secrets/`) |
| Voice | Free Kokoro voice `am_michael` blend at speed 1.2. Nothing to set up |
| Script writer | `claude.mode: session` (free: a Claude session writes the script) or `api` (needs `ANTHROPIC_API_KEY`) |
| YouTube | `python -m recap auth-youtube`, once, on a computer with a browser. Creates `secrets/youtube_token.json` |
| Music | Put royalty-free tracks in `assets/music/` (optional) |

## 1. Pick a series and get the chapters

**Allowed sources:**
- Free chapters on the official WEBTOON site.
- Chapters you bought on an official platform (WEBTOON, Tapas…) and captured yourself.
- Files you have the rights to.

**Not allowed:** scanlation sites (Asura Scans, Comix and similar). The importer takes files from any source, but the channel's rule is to use none of these.

**A series on WEBTOON with free chapters** (e.g. Doom Breaker, 102 free):
```bash
python -m recap add "doom breaker" --chapters-per-episode 3
```
This finds the series, counts the free chapters and adds a `source: webtoon` block to `config.yaml`. The pipeline downloads each chapter when it needs it.

**Chapters you bought and captured** (screenshots, PDF, CBZ/ZIP, EPUB, folders of images):
```bash
python -m recap import --series pick-me-up "Chapter 1" "Chapter 2" "Chapter 3"
```
- The series needs `manhwa.source: local` in `config.yaml`.
- Chapter numbers come from the file or folder names; `--start N` overrides them.
- Overlapping screenshots are fine, because the slicer cuts by panel.

Check progress any time with `python -m recap status`.

## 2. Panels and bubble text (automatic)

- **Slicer** (`recap/slicer.py`): cuts each long strip into panels at the gutters. It handles white, black or coloured gutters, and skips credit and blank panels.
- **Bubble OCR** (`recap/novelsync.py`): reads the speech bubbles of every panel, so the writer knows exactly what each character says.
- **Novel sync** (optional): if you have the novel, each chapter is matched to its novel passage. The novel only adds depth; narration never copies it.

## 3. The script

```bash
python -m recap make --series doom-breaker
```
With `claude.mode: session`, the command stops with exit code 3 and writes `workspace/<series>/episodes/ep_NNN/SCRIPT_BRIEF.md`. A Claude session (this chat, or the daily scheduled task) then:

1. Looks at every panel image in order, together with its bubble text.
2. Writes `script.json`:
   - **`hook_beats`:** a 30–60 s cold-open teaser. Each line sits over a chosen panel, raises questions without spoiling, and ends with "let's go back to the beginning".
   - **`segments`:** one line per panel, at most two panels per line, in panel order, covering every panel except blank, credit or ad panels.
   - **`meta`:** title (45–65 characters, ending `- Manhwa Recap`), tags, thumbnail panel and labels, and 2–3 Shorts picks.
3. Runs the **canon check**:
   - Every fact must come from the panels, the bubbles, earlier chapters or the novel.
   - No invented names, places or motives.
   - Opinions are phrased as opinions.
   - No reveal before the panel that shows it.
   - Each chapter ends on its cliffhanger.

With `claude.mode: api`, the same steps run automatically through the API, including an automatic fact-checking pass (`canon_check: true`).

**Writing rules** (in `recap/scriptwriter.py` and the brief):
- Present tense, fast and punchy.
- Open loops ("what does he know that they don't?").
- Dramatic irony, stakes, and a short take of our own every minute or two.
- No filler ("basically", "in this chapter").

## 4. The video (automatic)

```bash
python -m recap make --series doom-breaker --episode 1
```
Running `make` again with the script in place builds everything:

| Step | What happens |
|---|---|
| Narration | Each line is voiced separately (Kokoro, free). Audio is cached per line by text, so changing one line re-voices only that line |
| Timeline | Each line plays while its own panel is on screen; a two-panel line is split evenly across both. No panel is dropped |
| Clips | 1920×1080, 30 fps. The panel at full height over a blurred copy of itself; tall panels scroll, others slowly pan |
| Audio mix | Music ducked under the voice, normalised to −14 LUFS (YouTube's level) |
| Thumbnail | The chosen panel, saturated, with big yellow CAPS labels and arrows |
| Shorts | Vertical 1080×1920 clips: the teaser plus 2 story moments, with titles |
| SEO | Title, description with chapter timestamps (`0:00 Intro`, `0:34 Chapter 1`…), tags and hashtags |

Output goes to `workspace/<series>/episodes/ep_NNN/`: `video.mp4`, `thumbnail.jpg`, `shorts/`, `metadata.json`.

**Timing:** about 0.7 minutes of rendering per minute of video on 4 CPU cores. A 23-minute episode takes about 16 minutes; a 6-hour video about 4–4.5 hours.

## 5. Check, then publish

1. Watch the episode, or spot-check frames against the narration.
2. Upload:
   ```bash
   python -m recap upload --series doom-breaker
   ```
   - The first uploads should be `youtube.privacy: private`. Switch to `public` once you're happy.
   - Uploads go to the series playlist, with optional scheduled publish times.
3. `python -m recap run` does make + upload in one go, for schedules.

## 6. Running it every day

Pick one:
- **n8n + Docker:** import `n8n/manhwa-recap-workflow.json`. It calls the worker at 06:00, polls it and posts to Discord. Needs `claude.mode: api`.
- **Claude scheduled task:** free with session mode. The prompt is in `docs/scheduled-task-prompt.md`. Each day it runs `recap run`, writes the script when asked (exit code 3), renders, uploads and emails you a summary.

## 7. Launch plan (from the research)

Based on 186 videos from a top recap channel (median 229K views):

- **Premises that do best:** fighter/mercenary stories (558K median), academy (334K), noble (266K) and reincarnation (259K).
- **Order:**
  1. **Doom Breaker** (102 free chapters, top recap 4.36M views).
  2. **The Fistfighting Genius Mage.**
  3. **The Greatest Estate Developer** (1–7 free, more once bought).
  4. **Pick Me Up** (official on Tapas, once you send the chapters).
- **Format:** 20–25 minute episodes, 3–4 chapters each, uploaded regularly. Later, join them into 2–6 hour compilations.
- **Details:** `docs/channel-launch-plan.md`.

## 8. Troubleshooting

| Problem | Fix |
|---|---|
| `SCRIPT NEEDED` / exit code 3 | Normal in session mode: write `script.json` from the brief, then run `make --episode N` again |
| "no new chapters yet" | All free chapters are used; import bought chapters, or wait for new ones |
| Panel and narration out of step | Make sure each segment lists only the panels it describes, in order (max 2) |
| A panel is cut badly | Re-import that chapter with `--overwrite`; uneven screenshots work best with a little overlap |
| `ChapterNotAvailable` | That chapter is app-only or paid on WEBTOON; buy it and use `import` |
