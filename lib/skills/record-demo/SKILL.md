---
name: record-demo
description: >
  Make a video of a change or product working, in one of two modes. Narrated
  walkthrough: a scripted Playwright recording per beat with a local Kokoro voice,
  poster thumbnail, slides and review gates, for "make a demo video" or a walkthrough
  to share. Silent proof clip: tighten a screen recording with an intro slide and dead
  air cut, for "show me it works" or "record it working for the PR". Not for attaching
  a finished file to a PR (lib:upload-to-pr) or general transcoding (lib:ffmpeg).
---

# lib:record-demo

## When to use

Full routing detail, kept out of the always-loaded skill listing:

> Make a demo, walkthrough or proof video: "make a demo video", "record a walkthrough for the team", "a video for Slack", "show me it works", "record it working", "make a video for the PR", "the recording is too long", "cut the dead time out of this screen recording". Do NOT trigger for attaching an existing file to a PR or issue (lib:upload-to-pr), for converting, compressing or trimming media with no story (lib:ffmpeg), or for still screenshots.

## Pick the mode

| Ask | Mode | Output |
| --- | --- | --- |
| "Make a demo video", a walkthrough, a video people will watch in Slack or a meeting | **Narrated walkthrough** (below) | 1–3 minutes, poster first frame, voice, live product beats |
| "Show me it works", "record it working", proof on a pull request | **Silent proof clip** | 10–30 seconds, intro slide, no audio |

If the ask is unclear, a viewer outside the team means narrated; a reviewer checking a change means silent.

# Silent proof clip

## The standard

A proof video meets three rules:

1. **It opens with a slide** that says what the viewer is about to see, held long enough to read: about 220–250 words per minute plus 2 seconds. Keep the slide near 50 words, which is about 15 seconds.
2. **Nothing sits still for long.** An agent recording a browser spends most of the clip deliberating between steps, so the raw file is mostly frozen frames. One real 247-second recording had a single frozen stretch of 186 seconds. A viewer either gets bored or assumes something broke.
3. **You review and trim your own cut before you share it.** A deliberate hold is fine when it helps the viewer read a result. Everything else that is still gets cut. The aim is the most communication per second.

## Workflow

### 1. Plan the shots

List the 2–4 things the viewer must see, in order. Each should be a visible result, such as "the crop follows the new focal point", not an action like "click Save". Then write the slide text file: the first line is the title and the rest is the body.

```text
PR #42: profile card portraits at 400 × 400
1. The card loads a 400 × 400 portrait, shown at 100 × 100.
2. Focal point moved to the logo and saved: the crop follows.
3. Focal point moved to the face and saved: the crop follows again.

Red box: test overlay with the source size and the full crop.
```

Say on the slide anything the viewer would otherwise wonder about, such as a test overlay, test data or the local environment.

### 2. Stage before recording

Do everything that is not the proof first: log in, create test data, find element coordinates and inject any overlay. Then the recorded session is only the action. Every second of setup you record is a second you have to cut later, or one that confuses the viewer. Note what you changed so you can restore it afterwards.

### 3. Record

Use the host's recording tool: in T3 Code, `preview_recording_start` and `preview_recording_stop`. Elsewhere, on macOS, use `screencapture -v clip.mov` (stop it with Ctrl-C). As you go, note the recording time of each result frame, the moment the thing you planned to show is on screen. You can hold on those frames later.

Restore any test data you staged once recording ends.

### 4. Tighten

```bash
python3 -I "${CLAUDE_PLUGIN_ROOT}/skills/record-demo/scripts/tighten_video.py" \
  raw.mp4 demo.mp4 slide.txt \
  --hold-at 4.9:3 --hold-at 231.5:4 \
  --contact-sheet demo-sheet.png
```

The script keeps every moving stretch, caps each frozen stretch at `--cap` seconds (default 0.8), and holds the freeze at each `--hold-at T[:SECS]` for SECS seconds (default 4). It then prepends the slide. It needs `ffmpeg`, `ffprobe` and ImageMagick (`magick`, or `convert` on Linux) and names any that are missing.

Choosing holds:

- With timestamps from step 3, pass one `--hold-at` per result frame. T can be anywhere inside that freeze.
- Without them, run with `--auto-holds`. It holds the longest freeze before each scene cut (the screen just before a navigation) and the closing freeze, for `--auto-hold-secs` (default 3). It finds every result, but also holds intermediate pages such as an edit form. Read its `holds` list and the contact sheet, then rerun with only the useful ones as `--hold-at`.
- Any `--hold-at` overrides an automatic hold on the same freeze.

Other flags: `--wpm` sets the slide reading speed (default 220). `--font` and `--font-bold` set the slide fonts; by default the script uses Arial on macOS, then DejaVu Sans or Liberation Sans on Linux. `--scene` sets the cut threshold (default 0.2). The output has no audio track.

The script prints a JSON summary: `input_s`, `slide_s`, `action_s`, `output_s`, the `holds` with their output times, every freeze it found in the output, and `dead_air`. Exit code 1 means the output has a freeze that is longer than the cap and is not the slide or a hold. Exit code 2 means bad input or a missing tool.

### 5. Review before claiming done

Do not report the video as finished until you have looked at it:

- **Contact sheet.** Open `--contact-sheet` (1 frame per second). Check that each planned result is on screen long enough, that nothing important was cut, and that the slide renders cleanly (no clipped lines, readable size).
- **Freezes.** `dead_air` must be empty. If it is not, the usual cause is two freezes on the same screen separated by a frame that differs. Rerun with a lower `--cap`, or turn the spot into a deliberate `--hold-at` if the viewer needs it.
- **Length.** The action part, `output_s` minus `slide_s`, is usually 10–30 seconds. If it is longer, look for a section the shot list did not ask for.
- **Warnings.** The script warns when the slide runs over 60 words; shorten it.
- **Frame 0.** `scripts/check_video.py demo.mp4 --silent --allow 0:<slide_s>` confirms the first frame is neither black nor one flat colour, and that no still stretch outside the slide runs past 5 s.

Then report the input and output lengths, the holds and any remaining freezes. If you changed the cut after review, say what you changed and why.

### 6. Hand off

If the user wants the video on a pull request, use lib:upload-to-pr. Uploading publishes the file, so follow that skill's confirmation rules. Otherwise give the path to the finished file.


# Narrated walkthrough

The standard is the groups.drupal.org alpha walkthrough: 2½ minutes, a poster frame first, one live product beat per idea with a natural voice over it, and slides only to open and close. Animated HTML stages over screenshots, the macOS `say` voice, long still frames and a text-only first frame all fall well short of it. Do not improvise another method; copy the templates.

## Prerequisites

- `ffmpeg` and `ffprobe`; ImageMagick only for the silent mode.
- `uv` (it installs the Python packages each script declares).
- Node with Playwright and a browser: `npm i -D playwright && npx playwright install chromium` in the build folder, or point `PLAYWRIGHT` at an existing `node_modules/playwright` folder. Set `"browser": {"channel": "chrome"}` in `beats.json` to use installed Chrome, or `{}` for Playwright's Chromium.
- Apple Silicon for the voice: `tts_kokoro.py` runs Kokoro-82M on mlx-audio. Elsewhere the same script uses the `kokoro` PyTorch package, which is slower and has not been tested here. If neither runs, stop and say so. Do not swap in `say` or another robotic voice.
- A local site you can reset, with test users.

## Templates

Copy `${CLAUDE_PLUGIN_ROOT}/skills/record-demo/templates/` to `<video folder>/build/`. Project details go only in `beats.json` and `actions.mjs`:

| File | What it does |
| --- | --- |
| `beats.json` | Everything that varies: `site`, `viewport`, `browser`, `login` selectors, `brand` colours and font, `voice`, `speed`, `max_speed`, `hold_cap`, `output`, `pronounce` rules, `heard_ok` words, poster `shots`, the `poster`, and the `beats` (slides and clips, each with its `say` narration) |
| `actions.mjs` | One function per clip beat: stage, call `go()`, then act |
| `demo.mjs` | Shared config, Playwright loading and brand CSS |
| `record.mjs` | Records each clip beat in its own browser context, with a visible cursor and a `.demo-ring` highlight. Writes `clips/<id>.webm`, `clips/offsets.json` (the trim at `go()`) and `clips/choices.json` |
| `shots.mjs` | Takes clean screenshots for the poster at `shot_scale` (2x by default), with no cursor or ring. Beside each PNG it writes `shots/<name>.json`: the box of each selector named in the shot's `boxes`, and every visible line of text with its box |
| `slides.mjs` | Renders the slide beats and `slides/poster.png`, and writes `slides/poster.json`: the template used, any fallback warnings and the beats to check the poster against |
| `poster.mjs` | The five poster templates and the rules that pick and refuse them |
| `speak.py`, `scan_pron.py`, `tts_kokoro.py` | Apply the pronunciation rules, list the words Kokoro would guess, and write `audio/NN.wav` |
| `compose.py` | Builds the video: a 1 s poster segment, then one segment per beat, each at least as long as `LEAD + voice + TAIL`. Short clips hold their last frame and long ones play up to `max_speed` faster. Every segment is mono at 48 kHz. The poster is also embedded as cover art. With the `release` poster it follows the list and writes chapters (see step 7). Writes `tmp/timeline.json` |
| `README.template.md` | The README to fill in beside the video |

The record helpers are `open`, `login`, `go`, `wait`, `point`, `scrollTo`, `ring`, `type` and `click`, plus three that prove a result: `choose(input, typed, exact)` for autocompletes, `select(sel, label)` and `expectText(sel, text)`. Each records what the site really did and fails the beat on a mismatch.

## Workflow

### 1. Agree the story with the person first

Ask who watches and what they must see. Write one beat per thing they must see: a slide to open, live product beats, and a slide to close. Every middle beat is the real product, never a slide. Get agreement on the beat list before you script anything, because re-recording is the expensive step.

### 2. Write the beats

Fill in `beats.json`. Narration says what is on screen as it happens, in one to three short sentences per beat, which comes to about 8–15 seconds of voice. Slide text must not claim anything you have not verified, such as "every test passes", until you have checked it.

### 3. Stage and reset the site

Put the site into the state the first beat needs: users, content and settings. Beats that change the site run in order, so write down the reset command before you record. It goes in the README.

### 4. Record each beat

Write `actions.mjs`. Each beat logs in and opens its page, calls `go()`, then acts. Use `choose`, `select` or `expectText` for every choice and result the narration names, with an exact match. An autocomplete once picked "Drupalcon Orlando 2027 AI Summit" instead of the intended event, and a loose text match once passed on a page that said "No groups match these filters".

```bash
node record.mjs            # all beats, in order
node record.mjs c3         # one beat again (reset the site first if earlier beats changed it)
```

Read `clips/choices.json` and look at each clip's last frame (`ffmpeg -sseof -1 -i clips/c1.webm -frames:v 1 c1-end.png`). A beat that ran without error can still show the wrong thing.

### 5. Check pronunciation, then generate the voice

```bash
uv run scan_pron.py        # words Kokoro would guess
uv run tts_kokoro.py       # audio/NN.wav, or name beat ids to redo only those
```

Fix each guessed word with a `pronounce` rule (`["MidCamp", "Mid Camp"]`, or `["\\bcopied\\b", "[copied](/kˈɑpid/)"]` for an IPA spelling). Once you have listened to a word and it sounds right, add it to `heard_ok`. The scan must print `clean`.

### 6. Slides and poster

```bash
node shots.mjs && node slides.mjs
```

The poster is frame 0, which Slack and most players show as the thumbnail. Pick the template from the video's main point, not by habit:

| Template | When the video's main point is | Its block in `poster` |
| --- | --- | --- |
| `cards` (default) | A tour, or several separate results | `title`, up to 3 `chips` (40 characters each), 1–2 `cards` (`shot`, `x`, `y`, `scale`; `chip` puts that chip's number on the card, only where they match) |
| `number` | One measured result | `value`, optional `before`, `label`, `sourceBeat`, `caption`, and a `card` (`shot`, `crop` as `[x, y, w, h]`) that adds a second fact |
| `compare` | The same thing in two views | `mode` (`same-time` or `states`), and `left` and `right`, each with `label`, `shot`, `item` (a box name), `sourceBeat` and optional `crop` |
| `release` | A version and what it adds | `name`, `version`, and `items` (`text`, `sourceBeat`, optional `fromBeat` when the item's demo starts an earlier beat) in the order the video shows them |
| `zoom` | One new element on a familiar page | `shot`, `element` (a box name), `avoid` (box names such as the navigation), optional `context` crop, `sourceBeat` |

Name it in `poster.template`. Without that, `slides.mjs` uses the only template whose block is present and valid. When several are, it uses `cards` and lists them, so name one.

Every template except `release` shows real product screenshots. Take them with `shots.mjs`, never from recorded frames, because the demo cursor leaks into those. Name in each shot's `boxes` the elements a template points at: `{"feature": "main .event-card", "nav": "nav"}`.

The rules keep each template honest, and a template that breaks one falls back to `cards` with a warning:

- `number`: the value and `before` must appear on the verify shot (`verifyShot`, or the card's shot). The card's crop must not show the value again, and every number in the caption must be visible in the crop. The card tells the viewer something the headline does not, such as where the result lands.
- `compare`: `same-time` means two views that exist together and takes neutral labels. "Before" and "After" need `mode: "states"` and a left beat earlier than the right. The rings come from the `item` boxes and never cut neighbouring lines.
- `release`: at least 2 items, each shown in its `sourceBeat`, in video order. 2–3 items are columns, 4–6 a list, and 7 or more the first five plus "+ N more". It is the only template without a screenshot: the video shows each item.
- `zoom`: the element is enlarged 1.5–2x. It falls back when it cannot be enlarged at least 1.5x, or when the enlarged view would cover the element or anything in `avoid`.
- Text fits its box at 72 px for headlines and 40 px for body text and captions, or the template falls back. The kicker, the runtime, the release numerals and text inside screenshots are labels and are exempt.
- `cards` with no usable screenshot, more than three chips or a chip over 40 characters stops with an error.

Set `poster.runtime` to the length `compose.py` reports, as `m:ss`, and rebuild the poster if it changes. The poster layout is designed for 1600 × 900.

### 7. Compose

```bash
python3 -I compose.py
```

When the poster is a `release` list, the video keeps coming back to that list, so the viewer always knows which item is playing and how many are left:

- A slide beat with `"show": "list"` shows the list instead of its own slide. Use it for the intro, so the video opens on what the thumbnail promised.
- Each item's first beat (`fromBeat`, or else `sourceBeat`) opens on a 2 s card of the list with that item lit, the earlier ones ticked and the later ones dimmed. The narration starts over the card, so open that beat's `say` with the item ("Second, contextual filters…").
- Every clip from `fromBeat` to `sourceBeat` carries a corner badge: the item's number, "k of n" and its text.
- Chapters come from the same list: "Introduction" (or the first beat's `chapter`), one per item numbered as on the poster, then one per beat after the last item (its `chapter`, else its `title`). They are embedded in the video and written beside it as `<video>.chapters.txt`, the timestamps to paste into a YouTube description. YouTube drops every chapter when one is shorter than 10 s, so `compose.py` warns about short chapters: lengthen that item's narration or action.

`slides.mjs` renders these from the poster's list, as `slides/list-<k>.png` and `slides/badge-<k>.png`. The cards and badges appear only when the release poster actually rendered. When it fell back to `cards`, the video has no list and no chapters.

### 8. Review before claiming done

Run the check command that `compose.py` prints:

```bash
python3 -I "${CLAUDE_PLUGIN_ROOT}/skills/record-demo/scripts/check_video.py" ../demo.mp4 \
  --cap 5 --timeline tmp/timeline.json --sheet tmp/sheet.png
```

Every gate must pass before you report the video:

- **Frame 0 is the poster.** The check fails a black first frame (mean luma) or one flat colour (luma range and edge density); the PNCB video opened on solid navy, which is bright enough to pass the black check alone. It also requires the embedded cover art and fails when frame 0 does not match it (SSIM below 0.9), so players and Slack show the same thumbnail. Open the first frame yourself (`ffmpeg -i ../demo.mp4 -map 0:v:0 -frames:v 1 frame0.png`) and check that it shows the product (for `release`, the features) and states the right runtime.
- **The poster says what the video shows.** Read `slides/poster.json`: a warning means the template you chose fell back. Fix the input or accept `cards`. Open the last frame of every beat in `check_beats` beside the poster and check that each value, item or element is there.
- **The list and chapters match the video** (release poster only). Read `tmp/timeline.json` `chapters` or `<video>.chapters.txt`, and open one frame inside each chapter: it shows that item's badge, and the item's demo is what plays.
- **All audio is mono.** A stereo silent segment joined to mono narration once put the voice in the left ear only.
- **No freeze is longer than the hold cap** (`hold_cap`, 5 s by default), except on slides and beats marked `"hold": true`. A long freeze in a clip usually means the narration outruns the action. Add action, shorten the narration, or mark a deliberate hold.
- **`scan_pron.py` prints `clean`.**
- **You viewed the contact sheet.** Check the beat order, that every result is on screen, and that the slides are clean.
- **Each beat's real choice is verified** in `clips/choices.json` and in the clip's last frame.
- **A README sits next to the video**, from `README.template.md`, with the audience, the beats, what each beat picked, the reset steps and the rebuild steps.

Then report the length, the gate results and the path. Share it with lib:upload-to-pr or the destination the person names, following that skill's confirmation rules.
