# /// script
# requires-python = ">=3.12,<3.13"
# dependencies = [
#   "mlx-audio; sys_platform == 'darwin' and platform_machine == 'arm64'",
#   "kokoro>=0.9; sys_platform != 'darwin' or platform_machine != 'arm64'",
#   "misaki[en]", "num2words", "spacy", "soundfile", "numpy",
# ]
# ///
"""Voice a page-state's transcript with the Kokoro voice lib:record-demo uses: transcript.wav beside transcript.txt.

    python3 transcript_audio.py <run folder> --pages /path [/path ...] [--state NAME] [--browser chromium]

Never part of the default run: it speaks only the pages named. Each clip opens with the spoken label
"Simulated reading of the page's accessibility data, not recorded from a screen reader." and then the
summary of transcript.json (title, landmarks, headings, link counts, form controls, live-region changes),
never the whole reading order. The text transcript stays the evidence; the audio is for explaining a finding.

The voice and model loading are lib/skills/record-demo/templates/tts_kokoro.py's: Kokoro-82M on mlx-audio
on Apple Silicon (the kokoro PyTorch package elsewhere), voice af_heart at speed 0.98 (that skill's
defaults). That script reads its beats from beats.json and writes into its own folder, so it cannot be
imported; the loading below is the same few lines, adapted to speak a list of texts to named files.
`uv run --script` supplies the dependencies from the header above, so this file re-runs itself under uv
for the synthesis step and the rest runs on the standard library.
"""
import argparse
import json
import platform
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

VOICE, SPEED = "af_heart", 0.98


def clips(run, pages, state=None, browser="chromium"):
    """The (transcript folder, spoken text) pairs for the named pages; transcripts are written first if missing."""
    import transcript
    checks = Path(run) / "checks" if (Path(run) / "checks" / "run-meta.json").is_file() else Path(run)
    meta = json.loads((checks / "run-meta.json").read_text())
    found, pages_found = [], set()
    for c in meta.get("coverage", []):
        if c.get("browser") != browser or not c.get("folder") or c.get("page") not in pages:
            continue
        if state is not None and (c.get("state") or "") != state:
            continue
        folder = checks / c["folder"]
        identity = {"page": c.get("page"), "state": c.get("state"), "browser": browser, "template": c.get("template")}
        doc = transcript.write_folder(folder, identity)
        if doc:
            found.append((folder, transcript.speech_text(doc)))
            pages_found.add(c["page"])
    return found, sorted(set(pages) - pages_found)


def synthesize(job):
    """Kokoro as tts_kokoro.py loads it: mlx-audio on Apple Silicon, the kokoro package elsewhere."""
    import numpy as np
    import soundfile as sf
    if sys.platform == "darwin" and platform.machine() == "arm64":
        from mlx_audio.tts.utils import load_model
        model = load_model("mlx-community/Kokoro-82M-bf16")
        rate = model.sample_rate
        say = lambda t: [np.array(r.audio) for r in model.generate(text=t, voice=VOICE, speed=SPEED, lang_code="a")]  # noqa: E731
    else:
        from kokoro import KPipeline
        pipe, rate = KPipeline(lang_code="a"), 24000
        say = lambda t: [np.asarray(a) for _, _, a in pipe(t, voice=VOICE, speed=SPEED)]  # noqa: E731
    for item in job:
        sf.write(item["wav"], np.concatenate(say(item["text"])).astype(np.float32), rate)
        print(item["wav"], flush=True)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("run", nargs="?", help="the run folder (or its checks folder)")
    ap.add_argument("--pages", nargs="+", help="page paths to voice, such as / or /flights")
    ap.add_argument("--state", help="the scripted state's name; without it every state of the page is voiced")
    ap.add_argument("--browser", default="chromium")
    ap.add_argument("--synthesize", help=argparse.SUPPRESS)
    a = ap.parse_args(argv)
    if a.synthesize:
        return synthesize(json.loads(Path(a.synthesize).read_text()))
    if not a.run or not a.pages:
        ap.error("name the run folder and the pages to voice with --pages; audio is never part of the default run")
    found, missing = clips(a.run, a.pages, a.state, a.browser)
    if missing:
        sys.exit(f"transcript_audio: no {a.browser} page-state with evidence for {', '.join(missing)}")
    job = [{"text": text, "wav": str(folder / "transcript.wav")} for folder, text in found]
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "job.json"
        path.write_text(json.dumps(job))
        p = subprocess.run(["uv", "run", "--script", str(Path(__file__).resolve()), "--synthesize", str(path)])
    if p.returncode:
        sys.exit(f"transcript_audio: Kokoro synthesis failed (exit {p.returncode}); the first run downloads the model "
                 "(mlx-community/Kokoro-82M-bf16), so it needs the network once. No audio was faked.")


if __name__ == "__main__":
    main()
