# Spoken text for each beat: beats.json "say" with the "pronounce" rules applied.
# Each rule is [regex, replacement]. For a word Kokoro mispronounces, replace it with
# "[word](/IPA/)", e.g. ["\\bcopied\\b", "[copied](/kˈɑpid/)"]; scan_pron.py lists the guesses.
import json, pathlib, re

HERE = pathlib.Path(__file__).parent
CONFIG = json.loads((HERE / "beats.json").read_text())


def spoken(text):
    for pattern, replacement in CONFIG.get("pronounce", []):
        text = re.sub(pattern, replacement, text)
    return text


def beats():
    return CONFIG["beats"]
