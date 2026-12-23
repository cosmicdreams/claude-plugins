#!/usr/bin/env python3
"""After an agent edits a file in an enrolled workspace, run the profile's quick "edit" checks for it.

Feedback only: it never writes a receipt, so it cannot stand in for the full proof the gate requires.
See test-lab/references/verify-change.md.
"""
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from verify_change import select  # noqa: E402
from loops_emit import emit  # noqa: E402

POLICY = Path.home() / ".config/test-lab/projects.json"
BUDGET = 20
TAIL = 3000


def git(tree, *args):
    return subprocess.check_output(["git", "-C", str(tree), *args], timeout=5,
                                   stderr=subprocess.DEVNULL).decode().rstrip("\n")


def edited_file(event):
    data = event.get("tool_input") or {}
    path = data.get("file_path") or data.get("notebook_path")
    return Path(path) if isinstance(path, str) and path else None


def profile_for(file, projects):
    """The reviewed profile for the checkout holding file, or None when it is not enrolled."""
    matches = [Path(p) for p in projects if file.is_relative_to(Path(p))]
    if not matches:
        return None
    workspace = max(matches, key=lambda p: len(p.parts))
    project = projects[str(workspace)]
    tree = Path(git(file.parent, "rev-parse", "--show-toplevel")).resolve()
    if not tree.is_relative_to(workspace) or tree == workspace:
        return None
    # Same checkout rules as the gate: only the enrolled repository's own worktrees run checks.
    repo = project.get("repo", "")
    try:
        origin = git(tree, "remote", "get-url", "origin").removesuffix(".git")
    except subprocess.CalledProcessError:
        return None
    if origin not in ("https://github.com/" + repo, "git@github.com:" + repo):
        return None
    branch = git(tree, "branch", "--show-current")
    entry = project.get("branches", {}).get(branch)
    if entry:
        if Path(entry["tree"]).resolve() != tree:
            return None
    else:
        entry = project.get("default")
        if not entry:
            return None
        reference = Path(entry["reference"]).resolve(strict=True)
        listed = {Path(line[9:]).resolve() for line in git(reference, "worktree", "list", "--porcelain").splitlines()
                  if line.startswith("worktree ")}
        if not reference.is_relative_to(workspace) or tree not in listed:
            return None
    profile = Path(entry["profile"])
    raw = profile.read_bytes()
    if hashlib.sha256(raw).hexdigest() != entry["sha256"]:
        raise ValueError("profile changed since review: " + str(profile))
    return tree, json.loads(raw), workspace, branch


def run(tree, check, rel, budget):
    argv = [a.replace("{file}", rel) for a in check["argv"]]
    cwd = (tree / check.get("cwd", ".")).resolve()
    if not cwd.is_relative_to(tree):
        raise ValueError("working directory outside project")
    process = subprocess.Popen(argv, cwd=cwd, start_new_session=True, stdin=subprocess.DEVNULL,
                               stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    try:
        output, _ = process.communicate(timeout=min(check.get("timeout", 60), budget))
    except subprocess.TimeoutExpired:
        os.killpg(process.pid, signal.SIGKILL)
        process.communicate()
        return None, ""
    return process.returncode, output.decode(errors="replace")


def main():
    if not POLICY.exists():
        return 0
    event = json.load(sys.stdin)
    file = edited_file(event)
    if file is None or not file.is_absolute() or not file.is_file():
        return 0
    file = file.resolve()
    found = profile_for(file, json.loads(POLICY.read_text()))
    if found is None:
        return 0
    tree, config, workspace, branch = found
    rel = str(file.relative_to(tree))
    if rel.startswith("-"):
        return 0
    checks, _ = select(config, [rel], "edit")
    started = time.monotonic()
    observed = dt.datetime.now(dt.timezone.utc).isoformat().replace("+00:00", "Z")
    try:  # the commit the edit sits on: Loops counts this check only for that commit
        sha = git(tree, "rev-parse", "HEAD")
    except (OSError, subprocess.SubprocessError):
        sha = ""

    def report(status, detail=""):
        emit("quick.checked", workspace, branch,
             {"file": rel, "status": status, "held": status == "fail", "detail": detail[:200],
              "checks": [c["name"] for c in checks], "seconds": round(time.monotonic() - started, 1),
              "sha": sha, "observed_at": observed},
             "mac/test-lab-quick")
    failures, skipped = [], []
    deadline = time.monotonic() + BUDGET
    for index, check in enumerate(checks):
        left = deadline - time.monotonic()
        if left < 1:
            skipped.append(check["name"])
            continue
        code, output = run(tree, check, rel, left)
        if check["kind"] == "preflight" and code != 0:
            # The environment is not ready (for example DDEV stopped): say so, start nothing, block nothing.
            rest = ", ".join(c["name"] for c in checks[index + 1:]) or "none"
            print(json.dumps({"hookSpecificOutput": {"hookEventName": "PostToolUse", "additionalContext":
                              f"Quick checks not run ({check['name']} did not pass; {check.get('hint', '')}): {rest}"}}))
            report("skipped", check["name"] + " did not pass")
            return 0
        if code is None:
            skipped.append(check["name"])
        elif code:
            hint = check.get("hint", "")
            failures.append(f"FAIL {check['name']} (exit {code}) for {rel}\n{hint}\n{output[-TAIL:]}".strip())
    if failures:
        note = f"\nOver the {BUDGET}s budget, not run: {', '.join(skipped)}" if skipped else ""
        print(json.dumps({"decision": "block", "reason": "\n\n".join(failures) + note}))
        report("fail", failures[0].splitlines()[0])
    elif skipped:
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "PostToolUse", "additionalContext":
                          f"Quick checks over the {BUDGET}s budget, not run: {', '.join(skipped)}"}}))
        report("partial", "over budget: " + ", ".join(skipped))
    elif checks:
        report("pass")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, ValueError, KeyError, TypeError, AttributeError, subprocess.SubprocessError) as exc:
        # Feedback hooks must never stop the agent's work; say what broke instead.
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "PostToolUse",
                                                 "additionalContext": f"test-lab quick check unavailable: {exc}"}}))
        sys.exit(0)
