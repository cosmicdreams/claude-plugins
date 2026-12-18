# /// script
# requires-python = ">=3.12,<3.13"
# dependencies = [
#   "mlx-audio; sys_platform == 'darwin' and platform_machine == 'arm64'",
#   "kokoro>=0.9; sys_platform != 'darwin' or platform_machine != 'arm64'",
#   "misaki[en]", "num2words", "spacy", "soundfile", "numpy",
# ]
# ///
# Local Kokoro-82M narration, one mono WAV per beat: audio/<NN>.wav in beats.json order.
# Apple Silicon runs it on mlx-audio; elsewhere the kokoro (PyTorch) package.
# Usage: uv run tts_kokoro.py [beatId ...]   (voice and speed come from beats.json)
import pathlib, platform, sys
import numpy as np, soundfile as sf
sys.path.insert(0, str(pathlib.Path(__file__).parent))
from speak import CONFIG, beats, spoken

voice, speed = CONFIG.get("voice", "af_heart"), CONFIG.get("speed", 0.98)
out = pathlib.Path(__file__).parent / "audio"
out.mkdir(exist_ok=True)
if sys.platform == "darwin" and platform.machine() == "arm64":
    from mlx_audio.tts.utils import load_model
    model = load_model("mlx-community/Kokoro-82M-bf16")
    rate = model.sample_rate
    say = lambda t: [np.array(r.audio) for r in model.generate(text=t, voice=voice, speed=speed, lang_code="a")]
else:
    from kokoro import KPipeline
    pipe, rate = KPipeline(lang_code="a"), 24000
    say = lambda t: [np.asarray(a) for _, _, a in pipe(t, voice=voice, speed=speed)]
want = set(sys.argv[1:])
for i, b in enumerate(beats()):
    if want and b["id"] not in want:
        continue
    sf.write(out / f"{i:02d}.wav", np.concatenate(say(spoken(b["say"]))).astype(np.float32), rate)
    print(b["id"], end=" ", flush=True)
print("done")
