#!/usr/bin/env python3
"""Post "test-lab/proof" to a commit on GitHub when its proof passes the delivery check, so a branch rule can require it.

The profile must be the one enrolled for the branch: a proof with other checks says nothing about the reviewed ones.

Only a passing, current proof is posted. A missing status is how GitHub shows an unproven commit.
"""
import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))  # Run with -I, which drops it.
from verify_change import (ERRORS, check_delivery, delivery_history, git, require, select, snapshot,  # noqa: E402
                           verify, with_baseline)

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "hooks"))
from proof_gate import POLICY, allowed_target, default_entry  # noqa: E402

CONTEXT = "test-lab/proof"


def require_enrolled(root, profile, base):
    """The enrolled repository. Refuse unless this is the reviewed profile of the checkout's branch, unchanged, for a
    target it may be used on."""
    projects = json.loads(POLICY.read_text())
    inside = [Path(p) for p in projects if root.is_relative_to(Path(p))]
    require(inside, "this checkout is in no enrolled workspace")
    workspace = max(inside, key=lambda p: len(p.parts))
    project, branch = projects[str(workspace)], git(root, "branch", "--show-current")
    target = re.sub(r"^(?:refs/remotes/)?origin/", "", base)
    entry = project["branches"].get(branch)
    if entry is None:
        require("default" in project, "no reviewed profile for this branch")
        entry = default_entry(project["default"], workspace, branch, target)
    require(allowed_target(project, entry, target), "no reviewed profile for this branch and target")
    require(hashlib.sha256(profile.read_bytes()).hexdigest() == entry["sha256"], "this is not the profile enrolled for the branch")
    return project["repo"]


def main(argv=None, run=subprocess.run):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tree", default=".")
    parser.add_argument("--profile", required=True, type=Path)
    parser.add_argument("--base", required=True)
    args = parser.parse_args(argv)
    root = Path(git(args.tree, "rev-parse", "--show-toplevel")).resolve()
    repo = require_enrolled(root, args.profile, args.base)
    config = json.loads(args.profile.read_bytes())
    state = snapshot(root, args.base, args.profile)
    selected, uncovered = select(config, state["files"])
    with_baseline(state, config)
    folder = Path((delivery_history(state) / "latest").read_text())
    verify(folder, state, selected, uncovered)
    check_delivery(folder, state)
    origin = git(root, "remote", "get-url", "origin").removesuffix(".git")
    match = re.fullmatch(r"(?:https://github\.com/|git@github\.com:)([\w.-]+/[\w.-]+)", origin)
    require(match and match.group(1).casefold() == repo.casefold(), "origin is not the enrolled GitHub repository")
    said = json.loads((folder / "proof.json").read_text())["reason"][:140]
    done = run(["gh", "api", "--silent", "-X", "POST", f"repos/{match.group(1)}/statuses/{state['head']}",
                "-f", "state=success", "-f", "context=" + CONTEXT, "-f", "description=" + said],
               capture_output=True, text=True, timeout=30)
    require(done.returncode == 0, "GitHub refused the status: " + (done.stderr or "").strip()[:200])
    print(f"Posted {CONTEXT} to {state['head'][:10]} | {said}")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except ERRORS as error:
        print("Not posted |", error, file=sys.stderr)
        sys.exit(2)
