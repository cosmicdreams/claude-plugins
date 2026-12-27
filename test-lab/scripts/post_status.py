#!/usr/bin/env python3
"""Post "test-lab/proof" to a commit on GitHub when its proof passes the delivery check, so a branch rule can require it.

Only a passing, current proof is posted. A missing status is how GitHub shows an unproven commit.
"""
import argparse
import json
from pathlib import Path
import re
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))  # Run with -I, which drops it.
from verify_change import (ERRORS, check_delivery, delivery_history, git, require, select, snapshot,  # noqa: E402
                           verify, with_baseline)

CONTEXT = "test-lab/proof"


def main(argv=None, run=subprocess.run):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tree", default=".")
    parser.add_argument("--profile", required=True, type=Path)
    parser.add_argument("--base", required=True)
    args = parser.parse_args(argv)
    root = Path(git(args.tree, "rev-parse", "--show-toplevel"))
    config = json.loads(args.profile.read_bytes())
    state = snapshot(root, args.base, args.profile)
    selected, uncovered = select(config, state["files"])
    with_baseline(state, config)
    folder = Path((delivery_history(state) / "latest").read_text())
    verify(folder, state, selected, uncovered)
    check_delivery(folder, state)
    origin = git(root, "remote", "get-url", "origin").removesuffix(".git")
    match = re.fullmatch(r"(?:https://github\.com/|git@github\.com:)([\w.-]+/[\w.-]+)", origin)
    require(match, "origin is not a GitHub repository")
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
