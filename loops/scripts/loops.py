#!/usr/bin/env python3
"""Event bus for the inner and outer loops. See loops/references/design.md.

Subcommands:
  setup    install the local NATS server, its stream and key-value bucket (macOS)
  emit     publish one event
  import   read what already exists (worktrees, test-lab receipts, GitHub) and publish new events
  status   replay the stream and print where every unit is; --json for machines, --write-kv for the widget
  serve-gate  answer loops.gate.*.pr.requested by running the configured decider once per request

Events use CloudEvents field names in plain JSON. Nothing here knows about any agent tool.
"""
import argparse
import datetime as dt
import hashlib
import json
import os
import platform
import re
import secrets
import shutil
import subprocess
import sys
import time
from pathlib import Path

HOME = Path.home()
CONFIG = Path(os.environ.get("LOOPS_CONFIG", HOME / ".config/loops"))
STATE = Path(os.environ.get("LOOPS_STATE", HOME / ".local/state/loops"))
TESTLAB_PROJECTS = HOME / ".config/test-lab/projects.json"
TESTLAB_RUNS = HOME / ".local/state/test-lab/runs"
WORKSHOP = HOME / ".claude/workshop.json"
PLUGIN = Path(__file__).resolve().parent.parent
STREAM = "LOOPS_EVENTS"
BUCKET = "loops-state"
LABEL = "com.cosmicdreams.loops.nats"
GATE_LABEL = "com.cosmicdreams.loops.gate"
PORT = 4222
SLUG = re.compile(r"[^a-z0-9-]+")


class LoopsError(Exception):
    pass


def require(ok, message):
    if not ok:
        raise LoopsError(message)


# ---------- configuration ----------

def load_json(path, default=None):
    try:
        return json.loads(Path(path).read_text())
    except FileNotFoundError:
        if default is not None:
            return default
        raise


def steps_config():
    path = CONFIG / "loops.json"
    if not path.exists():
        path = PLUGIN / "templates/loops.json"
    return load_json(path)


def creds():
    path = CONFIG / "creds.json"
    require(path.exists(), "no credentials; run: loops.py setup")
    return load_json(path)


def nats_env():
    c = creds()
    env = dict(os.environ)
    env.pop("NATS_CONTEXT", None)
    env.update(NATS_URL=c["url"], NATS_USER=c["user"], NATS_PASSWORD=c["password"])
    return env


def nats(*args, check=True, timeout=60):
    exe = shutil.which("nats") or "/opt/homebrew/bin/nats"
    proc = subprocess.run([exe, *args], env=nats_env(), capture_output=True, text=True, timeout=timeout)
    if check and proc.returncode:
        raise LoopsError("nats " + " ".join(args[:2]) + " failed: " + (proc.stderr or proc.stdout).strip()[:300])
    return proc


# ---------- events ----------

def slug(text):
    return SLUG.sub("-", str(text).lower()).strip("-") or "unknown"


def make_event(etype, subject, project, data, source, when=None):
    when = when or dt.datetime.now(dt.timezone.utc)
    if isinstance(when, (int, float)):
        when = dt.datetime.fromtimestamp(when, dt.timezone.utc)
    stamp = when.astimezone(dt.timezone.utc).isoformat().replace("+00:00", "Z")
    ident = hashlib.sha256("|".join([source, etype, subject, stamp]).encode()).hexdigest()[:24]
    return {
        "specversion": "1.0",
        "id": ident,
        "source": source,
        "type": etype,
        "subject": subject,
        "time": stamp,
        "datacontenttype": "application/json",
        "data": dict(data, project=slug(project)),
    }


def publish(event):
    subject = "loops.evt." + event["data"]["project"] + "." + event["type"]
    nats("pub", "--no-templates", "--jetstream", "-H", "Nats-Msg-Id:" + event["id"], subject, json.dumps(event, separators=(",", ":")))


def replay():
    info = json.loads(nats("stream", "info", STREAM, "--json").stdout)
    count = info["state"]["messages"]
    if not count:
        return []
    out = nats("sub", "loops.evt.>", "--stream", STREAM, "--all", "--count", str(count), "--raw", timeout=120).stdout
    events = []
    for line in out.splitlines():
        line = line.strip()
        if line.startswith("{"):
            try:
                events.append(json.loads(line))
            except ValueError:
                continue
    return events


# ---------- projects and units ----------

def projects():
    """Enrolled workspaces, with their Jira prefixes from the workshop project map."""
    enrolled = load_json(TESTLAB_PROJECTS, {})
    pmap = load_json(WORKSHOP, {}).get("project_map", {})
    out = []
    for workspace, entry in enrolled.items():
        name = Path(workspace).name
        prefixes = []
        for key, value in pmap.items():
            if key.upper() == name.upper() or name in value.get("git_repos", []):
                prefixes = value.get("jira_prefixes", [])
        reference = (entry.get("default") or {}).get("reference") or str(Path(workspace) / "worktrees/main")
        out.append({"name": name, "slug": slug(name), "workspace": workspace, "repo": entry.get("repo"),
                    "reference": reference, "prefixes": prefixes})
    return out


def jira_key(text, prefixes):
    for prefix in prefixes:
        found = re.search(r"\b(" + re.escape(prefix) + r")-(\d+)\b", text or "", re.IGNORECASE)
        if found:
            return found.group(1).upper() + "-" + found.group(2)
    return None


def unit_for(project, branch, *texts):
    key = None
    for text in (branch, *texts):
        key = key or jira_key(text, project["prefixes"])
    return (key or project["slug"] + ":" + branch), key


SKIP_BRANCH = re.compile(r"^(main|master|develop|release/.*|hotfix/.*|verify/.*)$")


# ---------- importers (read only) ----------

def git(*args, cwd):
    proc = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, timeout=60)
    return proc.stdout if proc.returncode == 0 else ""


def import_worktrees(project, since):
    events = []
    out = git("worktree", "list", "--porcelain", cwd=project["reference"])
    for block in out.strip().split("\n\n"):
        fields = dict(line.split(" ", 1) for line in block.splitlines() if " " in line)
        path, ref = fields.get("worktree"), fields.get("branch", "")
        branch = ref.replace("refs/heads/", "")
        if not path or not branch or SKIP_BRANCH.match(branch):
            continue
        stamp = git("log", "-1", "--format=%ct", cwd=path).strip()
        when = int(stamp) if stamp.isdigit() else 0
        if when < since:
            continue
        subject, key = unit_for(project, branch)
        events.append(make_event("unit.picked", subject, project["slug"],
                                 {"key": key, "branch": branch, "title": branch, "ref": path},
                                 "mac/importer-worktrees", when))
    return events


def import_receipts(project, since, runs=TESTLAB_RUNS):
    events = []
    if not runs.exists():
        return events
    for proof in runs.glob("*/proof.json"):
        when = proof.stat().st_mtime
        if when < since:
            continue
        try:
            record = json.loads(proof.read_text())
        except ValueError:
            continue
        state = record.get("state") or {}
        root = state.get("root") or ""
        if state.get("all") or not root.startswith(project["workspace"].rstrip("/") + "/"):
            continue
        branch = git("branch", "--show-current", cwd=root).strip() if Path(root).exists() else ""
        if not branch or SKIP_BRANCH.match(branch):
            continue
        status = record.get("status", "")
        subject, key = unit_for(project, branch)
        events.append(make_event("proof.finished", subject, project["slug"],
                                 {"key": key, "branch": branch, "status": status, "held": status != "PASS",
                                  "detail": (record.get("reason") or "")[:200], "ref": proof.parent.name},
                                 "mac/importer-testlab", when))
    return events


def iso(text):
    return dt.datetime.fromisoformat(text.replace("Z", "+00:00"))


def import_github(project, since, runner=None):
    if not project.get("repo"):
        return []
    runner = runner or (lambda args: subprocess.run(args, capture_output=True, text=True, timeout=120).stdout)
    fields = "number,title,headRefName,state,createdAt,updatedAt,mergedAt,closedAt,reviewDecision,author,url,isCrossRepository"
    raw = runner(["gh", "pr", "list", "--repo", project["repo"], "--state", "all", "--limit", "60", "--json", fields])
    events = []
    for pr in json.loads(raw or "[]"):
        if iso(pr["updatedAt"]).timestamp() < since:
            continue
        if pr.get("isCrossRepository"):
            continue  # fork PRs are not our work; their titles must not name or close our units
        branch = pr["headRefName"]
        subject, key = unit_for(project, branch, pr["title"])
        base = {"key": key, "branch": branch, "title": pr["title"], "pr": pr["number"], "url": pr["url"],
                "author": (pr.get("author") or {}).get("login", "")}
        src = "mac/importer-github"
        events.append(make_event("pr.opened", subject, project["slug"], base, src, iso(pr["createdAt"])))
        if pr.get("reviewDecision") == "CHANGES_REQUESTED" and pr["state"] == "OPEN":
            events.append(make_event("review.updated", subject, project["slug"],
                                     dict(base, held=True, detail="changes requested"), src, iso(pr["updatedAt"])))
        if pr.get("mergedAt"):
            events.append(make_event("pr.merged", subject, project["slug"], base, src, iso(pr["mergedAt"])))
        elif pr["state"] == "CLOSED" and pr.get("closedAt"):
            events.append(make_event("unit.closed", subject, project["slug"], base, src, iso(pr["closedAt"])))
    return events


# ---------- state ----------

def placement(config):
    where = {}
    for loop, steps in config["loops"].items():
        for index, step in enumerate(steps):
            for etype in step.get("enters_on", []):
                where[etype] = (loop, index)
    return where


def reduce(events, config):
    where = placement(config)
    seen, units, unplaced = set(), {}, {}
    # Hooks know the branch, not the Jira key: send their events to the unit the key names.
    canon = {(d.get("project"), d.get("branch")): d["key"]
             for d in ((e.get("data") or {}) for e in events) if d.get("key") and d.get("branch")}
    for event in sorted(events, key=lambda e: (e.get("time", ""), e.get("id", ""))):
        if event.get("id") in seen:
            continue
        seen.add(event.get("id"))
        etype, subject, data = event.get("type"), event.get("subject"), event.get("data") or {}
        subject = canon.get((data.get("project"), data.get("branch")), subject)
        if etype == "unit.closed":
            held_branch = units.get(subject, {}).get("refs", {}).get("branch")
            if not held_branch or held_branch == data.get("branch"):
                units.pop(subject, None)  # only a close of the same branch ends the unit
            continue
        if etype not in where:
            unplaced[etype] = unplaced.get(etype, 0) + 1
            continue
        loop, step = where[etype]
        if units.get(subject, {}).get("last") == "pr.merged" and etype != "pr.merged":
            continue  # merged work is finished; a later proof of the same branch does not reopen it
        unit = units.setdefault(subject, {"unit": subject, "project": data.get("project"), "key": None,
                                          "title": None, "refs": {}})
        unit.update(loop=loop, step=step, held=bool(data.get("held")), detail=data.get("detail", ""),
                    since=event.get("time"), last=etype)
        unit["key"] = data.get("key") or unit["key"]
        if data.get("title") and (etype.startswith("pr.") or not unit["title"]):
            unit["title"] = data["title"]
        for name in ("branch", "pr", "url"):
            if data.get(name):
                unit["refs"][name] = data[name]
    return {"units": sorted(units.values(), key=lambda u: (u["loop"], u["step"], u["since"])), "unplaced": unplaced}


CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f]")


def clean(text):
    return CONTROL.sub(" ", str(text))


def render(state, config):
    lines = []
    for loop, steps in config["loops"].items():
        lines.append(loop.capitalize() + " loop")
        for index, step in enumerate(steps):
            here = [u for u in state["units"] if u["loop"] == loop and u["step"] == index]
            lines.append("  " + step["name"] + " (" + str(len(here)) + ")")
            for u in here:
                label = u["key"] or "no Jira issue"
                pr = " #" + str(u["refs"]["pr"]) if u["refs"].get("pr") else ""
                flag = "  HELD " + u["detail"] if u["held"] else ""
                line = u["project"] + "  " + label + pr + "  " + str(u["title"] or u["unit"])[:70] + flag
                lines.append("    " + clean(line))
    if state["unplaced"]:
        lines.append("Unplaced event types: " + ", ".join(sorted(state["unplaced"])))
    return "\n".join(lines)


# ---------- setup (macOS) ----------

NATS_CONF = """# Written by loops setup. Loopback only; the Windows link comes in phase 4.
server_name: loops-{host}
listen: 127.0.0.1:{port}
jetstream {{
  store_dir: "{store}"
  max_file_store: 2GB
  max_memory_store: 64MB
}}
authorization {{
  users = [ {{ user: "{user}", password: "{password}" }} ]
}}
"""

PLIST = """<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
<key>Label</key><string>{label}</string>
<key>ProgramArguments</key><array>{args}</array>
<key>RunAtLoad</key><true/>
<key>KeepAlive</key><true/>
<key>StandardOutPath</key><string>{log}</string>
<key>StandardErrorPath</key><string>{log}</string>
</dict></plist>
"""


def write_private(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as handle:
        handle.write(text)
    os.chmod(path, 0o600)


def setup(args):
    require(platform.system() == "Darwin", "setup supports macOS for now; Windows comes in phase 4")
    server = shutil.which("nats-server") or "/opt/homebrew/bin/nats-server"
    require(Path(server).exists() and (shutil.which("nats") or Path("/opt/homebrew/bin/nats").exists()),
            "install the NATS server and tool first: brew install nats-server nats")
    CONFIG.mkdir(parents=True, exist_ok=True)
    os.chmod(CONFIG, 0o700)
    (STATE / "nats").mkdir(parents=True, exist_ok=True)
    cred_path = CONFIG / "creds.json"
    if not cred_path.exists():
        write_private(cred_path, json.dumps({"url": "nats://127.0.0.1:%d" % PORT, "user": "loops",
                                             "password": secrets.token_urlsafe(24)}, indent=2) + "\n")
    c = load_json(cred_path)
    write_private(CONFIG / "nats.conf", NATS_CONF.format(host=slug(platform.node().split(".")[0]), port=PORT,
                                                         store=STATE / "nats", user=c["user"], password=c["password"]))
    if not (CONFIG / "loops.json").exists():
        write_private(CONFIG / "loops.json", (PLUGIN / "templates/loops.json").read_text())
    agent(LABEL, [server, "-c", str(CONFIG / "nats.conf")], STATE / "nats.log")
    for _ in range(30):
        if nats("server", "check", "connection", check=False).returncode == 0:
            break
        time.sleep(0.5)
    else:
        raise LoopsError("NATS did not start; see " + str(STATE / "nats.log"))
    if nats("stream", "info", STREAM, check=False).returncode:
        nats("stream", "add", STREAM, "--subjects", "loops.evt.>", "--storage", "file", "--retention", "limits",
             "--max-age", "8d", "--max-bytes", "1GB", "--discard", "old", "--dupe-window", "24h",
             "--replicas", "1", "--defaults")
    if nats("kv", "info", BUCKET, check=False).returncode:
        nats("kv", "add", BUCKET, "--history", "1")
    gate = steps_config().get("gate") or {}
    if gate.get("decider"):
        agent(GATE_LABEL, [sys.executable, "-I", str(Path(__file__).resolve()), "serve-gate"], STATE / "gate.log")
    print(json.dumps({"ok": True, "server": "nats://127.0.0.1:%d" % PORT, "stream": STREAM, "bucket": BUCKET,
                      "config": str(CONFIG / "loops.json"), "gate_service": bool(gate.get("decider")),
                      "gate_mode": gate.get("mode", "local")}))


def xml(text):
    return str(text).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def agent(label, argv, log):
    """Install or restart one launchd agent that runs argv at login and keeps it alive."""
    plist = HOME / "Library/LaunchAgents" / (label + ".plist")
    plist.parent.mkdir(parents=True, exist_ok=True)
    plist.write_text(PLIST.format(label=label, log=xml(log),
                                  args="".join("<string>" + xml(a) + "</string>" for a in argv)))
    domain = "gui/%d" % os.getuid()
    if subprocess.run(["launchctl", "print", domain + "/" + label], capture_output=True).returncode == 0:
        subprocess.run(["launchctl", "bootout", domain + "/" + label], capture_output=True)
        time.sleep(0.5)
    subprocess.run(["launchctl", "bootstrap", domain, str(plist)], check=True)


# ---------- commands ----------

def cmd_emit(args):
    data = json.loads(args.data) if args.data else {}
    event = make_event(args.type, args.subject, args.project, data, args.source)
    publish(event)
    print(event["id"])


def cmd_import(args):
    since = time.time() - args.days * 86400
    known = {e.get("id") for e in replay()}
    fresh = []
    for project in projects():
        if args.project and project["slug"] != slug(args.project):
            continue
        for importer in (import_worktrees, import_receipts, import_github):
            fresh.extend(e for e in importer(project, since) if e["id"] not in known)
    for event in fresh:
        publish(event)
    print(json.dumps({"published": len(fresh)}))


def cmd_status(args):
    config = steps_config()
    state = reduce(replay(), config)
    if args.project:
        state["units"] = [u for u in state["units"] if u["project"] == slug(args.project)]
    if args.write_kv:
        current = {slug(u["project"]) + "." + slug(u["unit"]): u for u in state["units"]}
        stored = set(nats("kv", "ls", BUCKET, check=False).stdout.split())
        for key in stored - set(current):
            nats("kv", "del", BUCKET, key, "--force")
        for key, unit in current.items():
            nats("kv", "put", BUCKET, key, json.dumps(unit))
    print(json.dumps(state, indent=2) if args.json else render(state, config))


def cmd_serve_gate(args):
    """Run `nats reply` for the gate. The decider reads the request from NATS_REQUEST_BODY, never a shell."""
    import shlex
    decider = (steps_config().get("gate") or {}).get("decider")
    require(isinstance(decider, list) and decider, "set gate.decider in " + str(CONFIG / "loops.json"))
    exe = shutil.which("nats") or "/opt/homebrew/bin/nats"
    os.execvpe(exe, [exe, "reply", "loops.gate.>", "--command", shlex.join(decider)], nats_env())


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("setup")
    emit = sub.add_parser("emit")
    emit.add_argument("--type", required=True)
    emit.add_argument("--subject", required=True)
    emit.add_argument("--project", required=True)
    emit.add_argument("--source", default="mac/cli")
    emit.add_argument("--data")
    imp = sub.add_parser("import")
    imp.add_argument("--days", type=int, default=14)
    imp.add_argument("--project")
    st = sub.add_parser("status")
    st.add_argument("--json", action="store_true")
    st.add_argument("--project")
    st.add_argument("--write-kv", action="store_true")
    sub.add_parser("serve-gate")
    args = parser.parse_args(argv)
    try:
        {"setup": setup, "emit": cmd_emit, "import": cmd_import, "status": cmd_status,
         "serve-gate": cmd_serve_gate}[args.cmd](args)
    except LoopsError as exc:
        print(json.dumps({"error": str(exc)}))
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
