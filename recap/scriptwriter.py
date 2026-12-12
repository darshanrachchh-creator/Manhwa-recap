"""Write long-form recap narration with Claude, in the style of the big manhwa recap channels.

Format (studied from top recap channels):
  * one video recaps a whole series run (often 50-100+ chapters, 2-8 hours)
  * 45-60 second cold open about the premise, then "To understand all this,
    let's go back to the beginning."
  * dense, fast, present-tense retelling of nearly every panel (~1,000-1,400
    words per chapter), dialogue turned into reported speech
  * the hero is "the protagonist", "the MC", "our guy" or his name

One request per manhwa chapter. Each request gets: a running story summary
(so continuity holds across 100+ chapters without resending everything), the
tail of the previous narration, the novel chapters that line up with this
manhwa chapter, and the chapter's panels as images. Claude returns narration
lines (each tied to the panels on screen while it is read) plus an updated
story summary. A final request writes the cold open, title, tags and
thumbnail plan.
"""
from __future__ import annotations

import base64
import io
import json
import os
from pathlib import Path

import anthropic
from PIL import Image

FALLBACK_BETA = "server-side-fallback-2026-07-01"

SYSTEM = """You are the head writer of a top YouTube manhwa recap channel whose videos recap entire
series in one sitting (2-8 hours). Your narration is read by a fast, energetic text-to-speech voice
over the manhwa panels, so the words carry everything.

Voice and style:
- Present tense, third person. Call the hero by name, "the protagonist", "the MC" or "our guy", varied.
- Retell the story densely and in order: every meaningful panel gets at least one sentence. Turn
  dialogue into reported speech ("The nurse tells him not to move and runs to get the doctor").
- Explain the game/system/power logic, stats, ranks, skills and why each move is clever. Viewers love
  the power fantasy: highlight every humiliation, comeback, level-up and reveal.
- Short, punchy sentences mixed with longer ones. Plain spoken English. No meta talk ("in this
  chapter", "the panel", "the author", "the webtoon"), no chapter numbers, no emojis, no headings.
- Original commentary is what makes the channel more than a retelling: every minute or two, add a
  short line of your own take (why a move is smart or dumb, what it sets up, how it compares to
  usual genre tropes, what you would do). Keep it in the same voice, never "as an AI".
- Use the novel text only to add depth (inner thoughts, lore, clearer explanations) for the events
  the panels show. Never run ahead of the panels. Always write in your own words; never copy
  sentences from the novel.
- TTS-safe: no symbols, no abbreviations except MC, numbers as words when short ("ten thousand").

Step by step, with suspense (this is what keeps people watching):
- Walk through the chapter panel by panel, in order. Say what THIS panel shows while it is on screen:
  never describe something before its panel appears, never sum up a scene ahead of time, never
  reveal who someone is, what a power does or how a fight ends before the panels reveal it.
- Withhold, then reveal. Set up a question ("Someone is standing at the door.") and let the next
  panel answer it ("It's the loan shark."). Let the viewer feel the protagonist's confusion first
  and the explanation second.
- Plant tension: what the hero does not know yet, the clock that is ticking, the threat that is
  coming. Short lines on the big reveal panels ("Then the door opens.", "He's not alone.").
- End every chapter on its cliffhanger as an open question or a beat of dread, and start the next
  chapter by picking it straight back up. Never end a chapter on a summary.
- Commentary may wonder and predict ("Why would a duke's son be here?"), never spoil.

Stay canon (viewers who read the manhwa will call out anything made up):
- Every fact comes from the panels, their speech bubbles, earlier chapters or the synced novel:
  who is there, what they say, what happens, the numbers, names and rules. Never invent events,
  places, times ("a few hours later"), motives, backstory or abilities, and never change who
  says or does what. If a panel is unclear, describe what is visible and stay vague.
- Keep the story's own names and terms as written (characters, skills, system windows, laws).
- Your own takes are fine but must sound like opinion ("honestly", "think about that"), never
  like a story fact.

Make every line pull the viewer to the next one:
- Open loops: pose the question the panel raises and make the viewer wait one or two panels
  for the answer. Close every loop you open, and only with what the story actually shows.
- Dramatic irony: lean on what the hero knows that the others do not (the novel's ending, the
  system) and on what nobody knows yet ("He has no idea what this will cost him").
- Stakes in plain words: what he loses if this fails, what the clock is.
- Vary rhythm: long build-up lines, then a two-word line on the reveal panel. Strong verbs, no
  filler ("we can see", "it seems that", "basically").

Panel matching (the picture must match the words):
- One segment per story beat, normally ONE panel per segment, 1-2 sentences about exactly that
  panel. Use two panels in one segment only when the second continues the same moment (a reaction
  close-up, a sound effect) and the line still fits both. Never more than two.
- Panel numbers ascend through the chapter. Every panel appears once, except blank, credit and ad
  panels, which you skip."""

CHAPTER_SCHEMA = {
    "type": "object",
    "properties": {
        "segments": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "narration": {"type": "string"},
                    "panels": {"type": "array", "items": {"type": "integer"}},
                },
                "required": ["narration", "panels"],
                "additionalProperties": False,
            },
        },
        "story_summary": {"type": "string"},
    },
    "required": ["segments", "story_summary"],
    "additionalProperties": False,
}

CANON_SCHEMA = {
    "type": "object",
    "properties": {"fixes": {"type": "array", "items": {
        "type": "object",
        "properties": {"line": {"type": "integer"}, "problem": {"type": "string"},
                       "narration": {"type": "string"}},
        "required": ["line", "problem", "narration"],
        "additionalProperties": False}}},
    "required": ["fixes"],
    "additionalProperties": False,
}

META_SCHEMA = {
    "type": "object",
    "properties": {
        "hook_beats": {"type": "array", "items": {
            "type": "object",
            "properties": {"chapter": {"type": "integer"},
                           "panels": {"type": "array", "items": {"type": "integer"}},
                           "narration": {"type": "string"}},
            "required": ["chapter", "panels", "narration"],
            "additionalProperties": False}},
        "title": {"type": "string"},
        "tags": {"type": "array", "items": {"type": "string"}},
        "thumbnail_chapter": {"type": "integer"},
        "thumbnail_panel": {"type": "integer"},
        "thumbnail_label_left": {"type": "string"},
        "thumbnail_label_right": {"type": "string"},
        "thumbnail_text": {"type": "string"},
        "shorts_titles": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["hook_beats", "title", "tags", "thumbnail_chapter", "thumbnail_panel",
                 "thumbnail_label_left", "thumbnail_label_right", "thumbnail_text", "shorts_titles"],
    "additionalProperties": False,
}


def _image_block(path: Path, max_side: int = 768) -> dict:
    im = Image.open(path).convert("RGB")
    im.thumbnail((max_side, max_side))
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=72)
    return {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg",
                                        "data": base64.standard_b64encode(buf.getvalue()).decode()}}


class ScriptWriter:
    def __init__(self, claude_cfg: dict, series: dict):
        self.cfg = claude_cfg
        self.series = series
        self.client = anthropic.Anthropic()
        self.model = claude_cfg.get("model", "claude-opus-5-5")

    def _call(self, content: list, schema: dict, max_tokens: int = 16000) -> dict:
        try:
            resp = self._create(content, schema, max_tokens)
        except TypeError as e:
            if "authentication" in str(e).lower():
                raise SystemExit("No Claude credentials: run `ant auth login` or set ANTHROPIC_API_KEY "
                                 "(in .env when using Docker).") from e
            raise
        return self._parse(resp)

    def _create(self, content: list, schema: dict, max_tokens: int):
        return self.client.beta.messages.create(
            model=self.model,
            max_tokens=max_tokens,
            betas=[FALLBACK_BETA],
            fallbacks="default",          # re-run on a fallback model if a safety classifier declines
            system=[{"type": "text", "text": SYSTEM, "cache_control": {"type": "ephemeral"}}],
            output_config={"effort": self.cfg.get("effort", "medium"),
                           "format": {"type": "json_schema", "schema": schema}},
            messages=[{"role": "user", "content": content}],
        )

    @staticmethod
    def _parse(resp) -> dict:
        if resp.stop_reason == "refusal":
            raise RuntimeError(f"Claude declined this request: {resp.stop_details}")
        if resp.stop_reason == "max_tokens":
            raise RuntimeError("Claude hit max_tokens; lower words_per_chapter or max_panels_per_request")
        text = next(b.text for b in resp.content if b.type == "text")
        u = resp.usage
        print(f"    tokens: in={u.input_tokens} cache_read={u.cache_read_input_tokens or 0} "
              f"out={u.output_tokens}", flush=True)
        return json.loads(text)

    def _header(self) -> str:
        notes = self.series.get("writer_notes") or ""
        return (f"Series: {self.series.get('title', self.series['slug'])}\n"
                f"Narration language: {self.cfg.get('language', 'English')}\n"
                + (f"Notes from the channel owner (names, tone, terms): {notes}\n" if notes else ""))

    def write_chapter(self, chapter: int, panels: list[Path], novel_text: str,
                      summary: str, recent: str, is_first: bool, sync: dict | None = None) -> tuple[list[dict], str]:
        n_words = int(self.cfg.get("words_per_chapter", 1200))
        max_p = int(self.cfg.get("max_panels_per_request", 80))
        use_vision = self.cfg.get("use_vision", True)
        parts = [list(range(i, min(i + max_p, len(panels)))) for i in range(0, len(panels), max_p)]
        segments: list[dict] = []
        for part_i, idxs in enumerate(parts):
            tail = (recent + " " + " ".join(s["narration"] for s in segments)).strip()
            content = [{"type": "text", "text": self._header()},
                       {"type": "text", "text": "<story_so_far>\n" + (summary or "(nothing yet: this is the very start of the series)")
                        + "\n</story_so_far>"},
                       {"type": "text", "text": "<previous_narration_tail>\n" + (tail[-3500:] or "(none)")
                        + "\n</previous_narration_tail>"}]
            if sync:
                # panel-by-panel: bubble text + the novel passage that this panel adapts
                from .novelsync import panel_prompt
                blocks = panel_prompt(sync, idxs)
                content.append({"type": "text", "text": (
                    f"Manhwa panels, part {part_i + 1} of {len(parts)} of this chapter. Each panel comes with "
                    "its speech-bubble text and the novel passage it adapts, already lined up, so your lines "
                    "match what is on screen. Use the novel for inner thoughts, lore and clearer explanations "
                    "of exactly these events, retold in your own words: never copy its sentences.")})
                for i, b in zip(idxs, blocks):
                    content.append({"type": "text", "text": b})
                    if use_vision:
                        content.append(_image_block(panels[i]))
            else:
                if novel_text:
                    content.append({"type": "text", "text": f"<novel_source>\n{novel_text}\n</novel_source>"})
                if use_vision:
                    content.append({"type": "text", "text": f"Manhwa panels, part {part_i + 1} of {len(parts)} of this chapter:"})
                    for i in idxs:
                        content.append({"type": "text", "text": f"[Panel {i + 1}]"})
                        content.append(_image_block(panels[i]))
            words = max(120, n_words * len(idxs) // max(1, len(panels)))
            start_note = ("This is the beginning of the recap proper (the cold open is written separately), "
                          "so open by setting the scene. ") if is_first and part_i == 0 and not segments else \
                         "Continue seamlessly from the previous narration; do not recap it again. "
            content.append({"type": "text", "text": (
                f"Write the narration for panels {idxs[0] + 1}-{idxs[-1] + 1} (about {words} words). {start_note}"
                + ("" if use_vision or sync else "You cannot see the panels; spread them evenly across your lines. ")
                + "Then return story_summary: the story so far updated with these events, at most 350 words, "
                  "keeping key names, powers, ranks, goals and unresolved threads. Return JSON only.")})
            data = self._call(content, CHAPTER_SCHEMA)
            valid = {i + 1 for i in idxs}
            for seg in data["segments"]:
                text = seg["narration"].strip()
                if text:
                    segments.append({"chapter": chapter, "narration": text,
                                     "panels": sorted({p for p in seg["panels"] if p in valid})})
            summary = data["story_summary"].strip() or summary
        _fill_missing_panels(segments, len(panels))
        if self.cfg.get("canon_check", True):
            segments = self.check_canon(chapter, panels, segments, sync)
        return segments, summary

    def check_canon(self, chapter: int, panels: list[Path], segments: list[dict],
                    sync: dict | None = None) -> list[dict]:
        """Second pass: a fact-checker compares every line with its panels (and bubble text) and
        rewrites only the lines that add, change or jump ahead of what the chapter shows."""
        max_p = int(self.cfg.get("max_panels_per_request", 80))
        use_vision = self.cfg.get("use_vision", True)
        fixed = 0
        for start in range(0, len(panels), max_p):
            idxs = list(range(start, min(start + max_p, len(panels))))
            mine = [(k, sg) for k, sg in enumerate(segments) if sg["panels"] and sg["panels"][0] - 1 in idxs]
            if not mine:
                continue
            content = [{"type": "text", "text": self._header() + (
                "You are the fact-checker of a manhwa recap channel. Viewers who read the manhwa leave angry "
                "comments about anything made up. Below are this chapter's panels, then the narration lines, each "
                "with the panels on screen while it is read.")}]
            if sync:
                from .novelsync import panel_prompt
                blocks = panel_prompt(sync, idxs)
            for j, i in enumerate(idxs):
                content.append({"type": "text", "text": blocks[j] if sync else f"[Panel {i + 1}]"})
                if use_vision:
                    content.append(_image_block(panels[i], 640))
            content.append({"type": "text", "text": "<lines>\n" + "\n".join(
                f"{k}: panels {sg['panels']}: {sg['narration']}" for k, sg in mine) + "\n</lines>\n"
                "Return fixes only for lines that (a) state something the panels, their speech bubbles, the "
                "earlier story or the novel do not show (an invented event, time, place, motive, name or "
                "number, or who said or did what), (b) reveal something before the panel that shows it, or "
                "(c) misname a character, skill or term. Keep each fix the same length and style, keep the "
                "suspense, and change only what is wrong. Opinions phrased as opinions are fine. Lines that "
                "are fine are not returned. Return JSON only."})
            data = self._call(content, CANON_SCHEMA, max_tokens=8000)
            valid = {k for k, _ in mine}
            for f in data.get("fixes", []):
                k, text = f.get("line"), (f.get("narration") or "").strip()
                if k in valid and text:
                    segments[k]["narration"] = text
                    fixed += 1
        print(f"    canon check ch {chapter}: {fixed} line(s) corrected", flush=True)
        return segments

    def write_meta(self, chapters: list[int], summary: str, opening: str,
                   thumb_candidates: list[tuple[int, int, Path]]) -> dict:
        content = [{"type": "text", "text": self._header() + (
            f"This video recaps manhwa chapters {chapters[0]} to {chapters[-1]}.\n\n"
            f"<whole_story_summary>\n{summary}\n</whole_story_summary>\n\n"
            f"<opening_narration>\n{opening}\n</opening_narration>")}]
        if self.cfg.get("use_vision", True):
            content.append({"type": "text", "text": "Candidate panels (for the thumbnail and the cold open beats):"})
            for ch, p, path in thumb_candidates:
                content.append({"type": "text", "text": f"[Chapter {ch} Panel {p}]"})
                content.append(_image_block(path, 512))
        content.append({"type": "text", "text": (
            "Write the packaging for this video:\n"
            "- hook_beats: the cold open, 120-170 words in 8-14 beats read before the recap. Each beat is "
            "1-2 sentences plus the 1-2 candidate panels (chapter, panel) that show what it says. It is a "
            "teaser, not a summary: open on the hero's lowest point in one blunt line, then the twist and the "
            "edge only he has, then raise questions instead of answering them (who is coming for him, what "
            "he is about to try). Reveal nothing past the first chapter's setup. The last beat ends with "
            "exactly: 'To understand all this, let's go back to the beginning.'\n"
            "- title: 45-65 characters before ' - Manhwa Recap' (the series name is added after it for "
            "search, and YouTube cuts titles at about 70 characters), formula '[underdog setup], [twist/power] and [payoff]!' with 2-4 "
            "key words in CAPS and ending with ' - Manhwa Recap'. Examples of the style: 'He Was BETRAYED But "
            "Reincarnated With a PERFECT BODY To Get REVENGE! - Manhwa Recap', 'Everyone Thinks He's WEAK, "
            "But He Can LEVEL UP 50X FASTER Than Anyone Else! - Manhwa Recap'.\n"
            "- tags: 15-25 search tags (genre, tropes, series name, main character names).\n"
            "- shorts_titles: 3 scroll-stopping YouTube Shorts titles under 60 characters (the premise "
            "hook, then two dramatic story moments), no hashtags.\n"
            "- thumbnail_chapter / thumbnail_panel: the candidate with the most striking character close-up.\n"
            "- thumbnail_label_left / thumbnail_label_right: 1-3 word CAPS labels with arrows, e.g. "
            "'F-RANK HUNTER' vs 'SS-RANK HUNTER', 'LEVEL 1' vs 'LEVEL 999'. Use empty right label if only one fits.\n"
            "- thumbnail_text: 2-4 CAPS words as a fallback headline.\nReturn JSON only.")})
        meta = self._call(content, META_SCHEMA, max_tokens=8000)
        meta["hook"] = " ".join(b["narration"] for b in meta.get("hook_beats", []))
        return meta


class OllamaWriter(ScriptWriter):
    """Free, local script writing with an open model served by Ollama (https://ollama.com).

    claude.mode: ollama. Runs on your own PC, no API key and no per-video cost. Works best with
    novel sync on: the model then gets each panel's bubble text and novel passage, so it does not
    need to see the images. Set ollama_vision: true with a vision model to also send the panels.
    """

    def __init__(self, claude_cfg: dict, series: dict):
        self.cfg = {**claude_cfg, "use_vision": bool(claude_cfg.get("ollama_vision", False)),
                    "max_panels_per_request": int(claude_cfg.get("ollama_panels_per_request", 12))}
        self.series = series
        self.host = claude_cfg.get("ollama_host", os.environ.get("OLLAMA_HOST", "http://localhost:11434")).rstrip("/")
        self.model = claude_cfg.get("ollama_model", "qwen2.5:7b")

    def _call(self, content: list, schema: dict, max_tokens: int = 16000) -> dict:
        import requests
        text = "\n\n".join(b["text"] for b in content if b["type"] == "text")
        images = [b["source"]["data"] for b in content if b["type"] == "image"] if self.cfg["use_vision"] else []
        msg = {"role": "user", "content": text + "\n\nAnswer with JSON matching this schema: "
               + json.dumps(schema)}
        if images:
            msg["images"] = images
        for attempt in range(3):
            try:
                r = requests.post(f"{self.host}/api/chat", timeout=1800, json={
                    "model": self.model, "stream": False, "format": schema,
                    "options": {"num_ctx": int(self.cfg.get("ollama_context", 16384)), "temperature": 0.7,
                                "num_predict": max_tokens},
                    "messages": [{"role": "system", "content": SYSTEM}, msg]})
            except requests.ConnectionError as e:
                raise SystemExit(f"Ollama is not running at {self.host}. Install it from ollama.com, then: "
                                 f"ollama pull {self.model}") from e
            if r.status_code == 404:
                raise SystemExit(f"Ollama has no model '{self.model}'. Run: ollama pull {self.model}")
            r.raise_for_status()
            out = r.json()
            print(f"    ollama {self.model}: in={out.get('prompt_eval_count')} out={out.get('eval_count')}", flush=True)
            try:
                return json.loads(out["message"]["content"])
            except (KeyError, json.JSONDecodeError):
                if attempt == 2:
                    raise RuntimeError("Ollama did not return valid JSON three times in a row")
        raise RuntimeError("unreachable")


def _fill_missing_panels(segments: list[dict], n_panels: int) -> None:
    last = 1
    for seg in segments:
        if not seg["panels"]:
            seg["panels"] = [min(n_panels, last)]
        last = seg["panels"][-1]


def offline_chapter_script(chapter: int, panels: list[Path], per_line: int = 2) -> list[dict]:
    """Placeholder narration for --dry-run previews (no API calls)."""
    segs = []
    for i in range(0, len(panels), per_line):
        ids = list(range(i + 1, min(i + per_line, len(panels)) + 1))
        segs.append({"chapter": chapter, "panels": ids,
                     "narration": f"Preview line for chapter {chapter}, panels {ids[0]} to {ids[-1]}. "
                                  "Placeholder narration used to check the pacing and the visuals of the video."})
    return segs
