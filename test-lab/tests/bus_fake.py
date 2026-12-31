"""A fake `nats` tool and loops credentials under a temporary home, for hook reporting tests."""
import json
from pathlib import Path
import sys
import time

FAKE = """#!{python}
import json, os, sys
with open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "nats.log"), "a") as log:
    log.write(json.dumps(sys.argv[1:]) + "\\n")
"""


def install(home, env):
    bin_dir = Path(home) / "bin"
    bin_dir.mkdir(parents=True, exist_ok=True)
    exe = bin_dir / "nats"
    exe.write_text(FAKE.format(python=sys.executable))
    exe.chmod(0o755)
    creds = Path(home) / ".config/loops/creds.json"
    creds.parent.mkdir(parents=True, exist_ok=True)
    creds.write_text(json.dumps({"url": "nats://127.0.0.1:1", "user": "u", "password": "p"}))
    env["PATH"] = str(bin_dir) + ":" + env.get("PATH", "")
    return Path(home) / "nats.log"


def published(log, want=1, wait=5.0):
    """Events the fake tool was asked to publish (publishing is detached, so wait for them)."""
    deadline = time.monotonic() + wait
    while True:
        lines = log.read_text().splitlines() if log.exists() else []
        if len(lines) >= want or time.monotonic() > deadline:
            break
        time.sleep(0.05)
    events = []
    for line in lines:
        argv = json.loads(line)
        assert argv[:3] == ["pub", "--no-templates", "--jetstream"], argv
        events.append((argv[-2], json.loads(argv[-1])))
    return sorted(events, key=lambda pair: pair[1]["time"])  # detached publishes can land out of order
