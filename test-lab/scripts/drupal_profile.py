"""Prepare a reviewable Drupal verifier profile without running the checks."""
import argparse
import json
from pathlib import Path
import re
import sys

import drupal_probe
from verify_change import ERRORS, digest, git, inputs, require, select, snapshot, strings

HERE = Path(__file__).resolve().parent
PROBE = HERE / "drupal_probe.py"


def identity(root, branch, project):
    require(root == Path(git(root, "rev-parse", "--show-toplevel")).resolve()
            and (root / ".git").is_file() and root.name not in ("main", "master")
            and branch not in ("main", "master")
            and git(root, "branch", "--show-current") == branch,
            "expected the ticket's dedicated linked worktree and branch")
    require(re.fullmatch(r"[a-z0-9][a-z0-9-]*", project), "invalid local project name")


def build(shared, ticket):
    require(set(shared) == {"checks", "browser"}, "expected project checks and browser")
    require({"project", "branch", "paths"} <= set(ticket) <=
            {"project", "branch", "paths", "before", "after"}, "invalid ticket fields")
    project, branch, paths = ticket["project"], ticket["branch"], ticket["paths"]
    require(strings(paths) and len(set(paths)) == len(paths), "expected unique ticket paths")
    require(isinstance(shared["checks"], list) and shared["checks"], "missing project checks")
    browser = shared["browser"]
    require(browser["kind"] == "playwright" and strings(browser.get("artifacts"))
            and browser.get("inputs"), "pin the browser test and require its screenshot")
    require(any(c["kind"] == "junit" for c in shared["checks"]), "missing project test suite")
    require(any(c["kind"] == "command" for c in shared["checks"]), "missing project command")
    require(all("paths" not in c for c in [*shared["checks"], browser]),
            "shared checks inherit ticket paths")

    def bind(check):
        # Replace whole arguments only. Never substitute into shell or script source.
        require(set(check.get("paths", paths)) <= set(paths), "check outside ticket paths")
        args = [{"{project}": project, "{branch}": branch}.get(s, s) for s in check["argv"]]
        return {"paths": paths, **check, "argv": args}

    def group(key):
        checks = ticket.get(key, [])
        require(isinstance(checks, list), "expected a list of ticket checks")
        return [bind(c) for c in checks]

    pinned = {str(PROBE): digest(PROBE)}
    start = dict(name="Verify local worktree and DDEV project", kind="preflight", paths=paths,
                 argv=["python3", "-B", str(HERE / "drupal_profile.py"), "identity", branch, project],
                 inputs={**pinned, str(HERE / "drupal_profile.py"): digest(Path(__file__))})
    probe = ["python3", "-B", str(PROBE), "--project", project]
    begin = dict(name="Begin browser observation", paths=paths, kind="preflight", inputs=pinned,
                 argv=probe + ["begin", "{evidence}"])
    end = dict(name="End browser observation", paths=paths, kind="assert", inputs=pinned,
               argv=probe + ["end", "{evidence}"], expect="no new runtime errors",
               observe_after=browser["name"])
    # Force the browser origin from the same checked project. The spec reads TEST_LAB_ORIGIN.
    web = bind(browser)
    web["argv"] = ["env", f"TEST_LAB_ORIGIN=https://{project}.ddev.site", *web["argv"]]
    return {"checks": [start, *group("before"), *map(bind, shared["checks"]),
                       begin, web, end, *group("after")]}


def prepare(root, base, shared, ticket, output):
    identity(root, ticket["branch"], ticket["project"])
    require(not output.resolve().is_relative_to(root), "keep the profile outside the tested checkout")
    profile = build(shared, ticket)
    state = snapshot(root, base, Path(__file__))
    chosen, missing = select(profile, state["files"])
    require(chosen and chosen[0] is profile["checks"][0], "no ticket paths selected")
    require(not missing, f"{len(missing)} changed paths lack checks")
    require(len(chosen) == len(profile["checks"]), "ticket check does not match this change")
    for check in chosen:
        inputs(root, check)
    with output.open("x") as stream:
        json.dump(profile, stream, indent=2)
        stream.write("\n")
    print(f"Prepared {len(chosen)} checks for {len(state['files'])} paths, dirty={state['dirty']}")
    print("Review profile before running. SHA-256", digest(output))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest="action", required=True)
    verify = actions.add_parser("identity")
    verify.add_argument("branch")
    verify.add_argument("project")
    create = actions.add_parser("prepare")
    create.add_argument("--tree", type=Path, default=Path.cwd())
    create.add_argument("--base", required=True)
    for flag in ("shared", "ticket", "output"):
        create.add_argument("--" + flag, required=True, type=Path)
    args = parser.parse_args()
    if args.action == "identity":
        identity(Path.cwd(), args.branch, args.project)
        drupal_probe.project(args.project)
    else:
        prepare(args.tree.resolve(), args.base, json.loads(args.shared.read_bytes()),
                json.loads(args.ticket.read_bytes()), args.output)


if __name__ == "__main__":
    try:
        main()
    except ERRORS as exc:
        print("UNVERIFIED |", exc, file=sys.stderr)
        sys.exit(2)
