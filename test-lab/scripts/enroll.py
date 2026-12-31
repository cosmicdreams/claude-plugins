"""Opt a project's workspace into the proof gate, or out of it. See test-lab/references/verify-change.md.

enroll pins one reviewed profile for every branch in the workspace. The gate then needs the latest
clean receipt for the exact checkout, commit and target before a pull request can be created.
"""
import argparse
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))  # Run with -I, which drops it.
from verify_change import ERRORS, require, select  # noqa: E402

POLICY = Path.home() / ".config/test-lab/projects.json"
GATE = Path(__file__).resolve().parents[1] / "hooks/proof_gate.py"


def git(root, *args):
    return subprocess.check_output(["git", "-C", str(root), *args], text=True,
                                   stderr=subprocess.DEVNULL, timeout=15).strip()


def load():
    if not POLICY.exists():
        return {}
    projects = json.loads(POLICY.read_text())
    require(isinstance(projects, dict), "expected a workspace map in " + str(POLICY))
    return projects


def save(projects):
    POLICY.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    if POLICY.exists():
        shutil.copy2(POLICY, POLICY.with_name(POLICY.name + time.strftime(".bak-%Y%m%d-%H%M%S")))
    tmp = POLICY.with_suffix(".tmp")
    tmp.write_text(json.dumps(projects, indent=2) + "\n")
    tmp.replace(POLICY)


def reference_of(workspace, given):
    reference = Path(given).resolve(strict=True) if given else workspace / "worktrees/main"
    if not given and not reference.exists():
        reference = workspace
    require(reference.is_relative_to(workspace), "the reference checkout must be inside the workspace")
    require(Path(git(reference, "rev-parse", "--show-toplevel")).resolve() == reference,
            "no git checkout at " + str(reference))
    return reference


def repository(reference):
    origin = git(reference, "remote", "get-url", "origin").removesuffix(".git")
    match = re.fullmatch(r"(?:https://github\.com/|git@github\.com:)([\w.-]+/[\w.-]+)", origin)
    require(match, "origin is not a GitHub repository: " + origin)
    return match.group(1)


def codex_hooks(workspace):
    """Codex reads hooks from the workspace, not from the Claude plugin. Never overwrite others."""
    path = workspace / ".codex/hooks.json"
    command = f"{sys.executable} -I {GATE}"
    wanted = {"description": "test-lab proof gate", "hooks": {"PreToolUse": [{
        "matcher": "^(Bash|mcp__.*__pull_request_(create|merge)|pull_request_(create|merge))$",
        "hooks": [{"type": "command", "command": command, "timeout": 30}]}]}}
    if path.exists():
        entries = json.loads(path.read_text()).get("hooks", {}).get("PreToolUse", [])
        if wanted["hooks"]["PreToolUse"][0] in entries:
            return "Codex hook already present: " + str(path)
        if any("proof_gate.py" in str(hook.get("command")) for e in entries for hook in e.get("hooks", [])):
            return (f"Codex: the proof gate entry in {path} is OUT OF DATE and may miss requests. Replace it "
                    "with this one, then trust it in /hooks:\n"
                    + json.dumps(wanted["hooks"]["PreToolUse"][0], indent=2))
        return (f"Codex: {path} already exists, so it was left alone. Add this PreToolUse entry "
                "by hand, then trust it in /hooks:\n"
                + json.dumps(wanted["hooks"]["PreToolUse"][0], indent=2))
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps(wanted, indent=2) + "\n")
    return f"Codex hook written to {path}. Trust it in Codex /hooks, then restart the session."


def enroll(args):
    workspace = Path(args.workspace).resolve(strict=True)
    reference = reference_of(workspace, args.reference)
    profile = Path(args.profile).resolve(strict=True)
    require(not profile.is_relative_to(workspace), "keep the reviewed profile outside the workspace")
    raw = profile.read_bytes()
    select(json.loads(raw), [])  # Rejects an invalid profile before anything is written.
    projects = load()
    for other in projects:
        require(other == str(workspace) or not (Path(other).is_relative_to(workspace)
                                                or workspace.is_relative_to(Path(other))),
                "overlaps the enrolled workspace " + other)
    project = projects.setdefault(str(workspace), {"repo": repository(reference), "branches": {}})
    require(project["repo"] == repository(reference), "origin differs from the enrolled repository")
    default = {"reference": str(reference), "profile": str(profile),
               "sha256": hashlib.sha256(raw).hexdigest()}
    kept = (project.get("default") or {}).get("bases")  # a new profile does not widen where it may be used
    if args.bases:
        default["bases"] = [b.strip() for b in args.bases.split(",") if b.strip()]
    elif kept:
        default["bases"] = kept
        print("Allowed targets kept: " + ", ".join(kept) + ". Change them with --bases.")
    project["default"] = default
    save(projects)
    print(f"Enrolled {workspace} ({project['repo']}). Profile {profile.name} pinned at "
          f"{default['sha256'][:12]}.")
    print("Prove a branch from its checkout:")
    print(f"  python3 -I {GATE.parents[1] / 'scripts/verify_change.py'} --profile {profile} "
          "--base refs/remotes/origin/<target>")
    if args.codex:
        print(codex_hooks(workspace))
    return 0


def unenroll(args):
    workspace = str(Path(args.workspace).resolve())
    projects = load()
    require(workspace in projects, "not enrolled: " + workspace)
    del projects[workspace]
    save(projects)
    print(f"Unenrolled {workspace}. The gate no longer checks it. A .codex/hooks.json stays; "
          "it does nothing for a workspace that is not enrolled.")
    return 0


def status(_args):
    for workspace, project in load().items():
        default = project.get("default")
        scope = "every branch" if default else "listed branches only"
        print(f"{workspace} ({project.get('repo')}): {scope}; "
              f"{len(project.get('branches', {}))} branch entries")
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    on = sub.add_parser("enroll", help="opt a workspace in with one reviewed profile")
    on.add_argument("--workspace", required=True, help="outer workspace holding the worktrees")
    on.add_argument("--profile", required=True, help="reviewed profile, outside the workspace")
    on.add_argument("--reference", help="main reference checkout (default worktrees/main)")
    on.add_argument("--bases", help="comma-separated allowed targets (default: as enrolled before, else any)")
    on.add_argument("--codex", action="store_true", help="also write the workspace Codex hook")
    off = sub.add_parser("unenroll", help="opt a workspace out")
    off.add_argument("--workspace", required=True)
    sub.add_parser("status", help="list enrolled workspaces")
    args = parser.parse_args(argv)
    try:
        return {"enroll": enroll, "unenroll": unenroll, "status": status}[args.action](args)
    except (*ERRORS, subprocess.SubprocessError) as error:
        print("Not changed |", error, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
