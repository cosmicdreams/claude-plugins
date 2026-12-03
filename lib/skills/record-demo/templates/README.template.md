# TITLE

`OUTPUT.mp4`: RUNTIME, WIDTH×HEIGHT, mono narration (Kokoro VOICE), opens on a poster frame. Built DATE on SITE (checkout PATH, branch BRANCH, commit SHA).

For: WHO WATCHES. They must see: WHAT THEY MUST SEE.

Beats: one line each, in order, naming what the viewer sees and what was really picked (from `build/clips/choices.json`).

## Reset the site

The beats change the site in order, so reset it before re-recording: `EXACT COMMAND OR STEPS` (database import, test users and their passwords, content ids the beats use).

## Rebuild (in `build/`)

1. Edit `beats.json` (narration, slides, poster, pronunciation); `uv run scan_pron.py` until clean.
2. `uv run tts_kokoro.py`
3. `node shots.mjs && node slides.mjs`
4. `node record.mjs` (all beats, in order, after the reset)
5. `python3 -I compose.py`, then the `check_video.py` command it prints.

Playwright: `PLAYWRIGHT=PATH` or `npm i -D playwright` here. Anything time-sensitive (live feeds, dates): say when to re-record.
