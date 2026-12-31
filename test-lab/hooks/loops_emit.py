"""Report a hook's result to the loops event bus when one is set up on this machine.

Fire and forget: it starts the `nats` tool detached and returns at once. A missing bus,
missing tool or failed publish never changes what the hook decides.
See loops/references/design.md for the event shape.
"""
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess

CONFIG = Path(os.environ.get("LOOPS_CONFIG", Path.home() / ".config/loops"))
SLUG = re.compile(r"[^a-z0-9-]+")


def slug(text):
    return SLUG.sub("-", str(text).lower()).strip("-") or "unknown"


def credentials():
    try:
        return json.loads((CONFIG / "creds.json").read_text())
    except (OSError, ValueError):
        return None


def nats_exe():
    return shutil.which("nats") or next((p for p in ("/opt/homebrew/bin/nats", "/usr/local/bin/nats")
                                         if Path(p).exists()), None)


def env_for(creds):
    env = {k: v for k, v in os.environ.items() if k != "NATS_CONTEXT"}
    env.update(NATS_URL=creds["url"], NATS_USER=creds["user"], NATS_PASSWORD=creds["password"])
    return env


def event(etype, workspace, branch, data, source, ident=None):
    project = slug(Path(workspace).name)
    when = dt.datetime.now(dt.timezone.utc).isoformat().replace("+00:00", "Z")
    subject = project + ":" + (branch or "unknown")
    basis = ["id", etype, ident] if ident else [source, etype, subject, when]
    ident = hashlib.sha256("|".join(basis).encode()).hexdigest()[:24]
    return {"specversion": "1.0", "id": ident, "source": source, "type": etype, "subject": subject,
            "time": when, "datacontenttype": "application/json",
            "data": dict(data, project=project, branch=branch or "")}


def spawn(argv, env):
    subprocess.Popen(argv, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL, start_new_session=True)


def emit(etype, workspace, branch, data, source, ident=None):
    """Publish one event; returns it, or None when there is no bus. Never raises."""
    try:
        creds, exe = credentials(), nats_exe()
        if not creds or not exe:
            return None
        evt = event(etype, workspace, branch, data, source, ident)
        subject = "loops.evt." + evt["data"]["project"] + "." + etype
        spawn([exe, "pub", "--no-templates", "--jetstream", "-H", "Nats-Msg-Id:" + evt["id"], subject,
               json.dumps(evt, separators=(",", ":"))], env_for(creds))
        return evt
    except Exception:  # noqa: BLE001 - reporting must never break the hook
        return None


def gate_mode():
    """"bus" when loops.json asks for the pull request gate to run as a service; otherwise "local"."""
    try:
        gate = json.loads((CONFIG / "loops.json").read_text()).get("gate") or {}
        return "bus" if gate.get("mode") == "bus" else "local"
    except (OSError, ValueError, AttributeError):
        return "local"


def gate_request(project, payload, timeout=20):
    """Ask the gate service; the parsed reply, or None when nothing answered. Never raises."""
    try:
        creds, exe = credentials(), nats_exe()
        if not creds or not exe:
            return None
        proc = subprocess.run([exe, "request", "--no-templates", "--raw", "--timeout", "%ds" % timeout,
                               "loops.gate." + slug(project) + ".pr.requested", json.dumps(payload)],
                              env=env_for(creds), stdin=subprocess.DEVNULL, capture_output=True, text=True,
                              timeout=timeout + 1)
        reply = json.loads(proc.stdout.strip().splitlines()[-1])
        return reply if isinstance(reply, dict) else None
    except Exception:  # noqa: BLE001 - any failure is "no answer", which refuses
        return None
