# Daily Claude scheduled task

Create it in Claude Code on the web (or ask Claude in a session with this repository to create it):
a new session each run, in a cloud environment that has this repository and allows these hosts:
`www.webtoons.com`, `webtoon-phinf.pstatic.net` (or your manhwa source), plus `www.googleapis.com`
and `oauth2.googleapis.com` if it uploads to YouTube. Give it the **Gmail** connector.

Put `config.yaml` (with `claude.mode: session`) and, for uploads, `secrets/` in the environment
or in a private branch. Never commit `.env` or tokens to a public repository.

## Prompt

```
You run my manhwa recap channel. In the manhwa-recap-automation repository:

1. pip install -r requirements.txt (skip if already installed); make sure ffmpeg is installed.
2. Run: python -m recap run
   - Exit code 0: an episode was made (and uploaded if YouTube is enabled). Go to step 4.
   - Exit code 3: it printed "SCRIPT NEEDED ... follow <SCRIPT_BRIEF.md>". Go to step 3.
   - Anything else: go to step 4 and report the error with the last 30 log lines.
3. Open that SCRIPT_BRIEF.md and follow it exactly: look at every panel image it lists, in order,
   and write script.json next to it in the style described. Write the narration in your own
   words. Then run the make command at the bottom of the brief, then python -m recap upload
   if YouTube is enabled in config.yaml.
4. Run python -m recap status. Email me with Gmail (send to myself) with the subject
   "Manhwa recap: <series> episode <N>": the title, the YouTube link or the video path,
   the episode length, and anything that went wrong.
Do not change config.yaml, credentials or the code.
```
