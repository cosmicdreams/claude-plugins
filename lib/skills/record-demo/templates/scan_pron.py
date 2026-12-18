# /// script
# requires-python = ">=3.12,<3.13"
# dependencies = ["misaki[en]", "num2words", "spacy"]
# ///
# Lists the words Kokoro's phonemizer does not know, so it would guess them. Add a
# "pronounce" rule in beats.json for each, or, once you have listened and it sounds right,
# add the word to "heard_ok". Rerun until it prints "clean".
import pathlib, sys
sys.path.insert(0, str(pathlib.Path(__file__).parent))
from speak import CONFIG, beats, spoken
from misaki import en

g2p = en.G2P(trf=False, british=False)
ok, dirty = {w.lower() for w in CONFIG.get("heard_ok", [])}, 0
for b in beats():
    _, tokens = g2p(spoken(b["say"]))
    unknown = [t.text for t in tokens if (t.phonemes is None or "❓" in t.phonemes) and t.text.lower() not in ok]
    if unknown:
        dirty += 1
        print(b["id"], unknown)
print("clean" if not dirty else f"{dirty} beat(s) have guessed words")
sys.exit(1 if dirty else 0)
