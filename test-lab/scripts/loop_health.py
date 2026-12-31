#!/usr/bin/env python3
"""Nightly loop health: prove an enrolled project's target branch with every check, more than once,
and report failures, flaky cases and drift between the reviewed profile and the tests that ran.

Reports and a drafted profile go to --out. It never changes the reviewed profile or the policy.
See test-lab/references/loop-health.md.
"""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import xml.etree.ElementTree as ET

sys.path.insert(0, str(Path(__file__).resolve().parent))
from verify_change import playwright_cases  # noqa: E402

RUNNER = Path(__file__).resolve().parent / "verify_change.py"
POLICY = Path.home() / ".config/test-lab/projects.json"


def git(tree, *args, timeout=30):
    return subprocess.check_output(["git", "-C", str(tree), *args], timeout=timeout,
                                   stderr=subprocess.DEVNULL).decode().rstrip("\n")


def checkout(workspace, project, night):
    """The dedicated health checkout, verified to belong to the enrolled repository and to be clean."""
    tree = Path(night["tree"]).resolve(strict=True)
    if not tree.is_relative_to(workspace) or tree == workspace or \
            Path(git(tree, "rev-parse", "--show-toplevel")).resolve() != tree:
        raise ValueError("health checkout must be its own worktree inside the workspace")
    origin = git(tree, "remote", "get-url", "origin").removesuffix(".git")
    if origin not in ("https://github.com/" + project["repo"], "git@github.com:" + project["repo"]):
        raise ValueError("health checkout is not the enrolled repository")
    if git(tree, "status", "--porcelain"):
        raise ValueError("health checkout has local changes; it is for health runs only")
    return tree


def case_outcomes(kind, output):
    """Map each executed case to passed, failed or skipped, from a JUnit or Playwright report."""
    found = {}
    if kind == "playwright":
        for name, test in playwright_cases(json.loads(output.read_bytes())):
            last = test["results"][-1]["status"] if test["results"] else "skipped"
            found[name] = "skipped" if last == "skipped" else "passed" if last == "passed" else "failed"
    else:
        for case in ET.parse(output).getroot().iter("testcase"):
            name = case.attrib["classname"] + "/" + case.attrib["name"]
            found[name] = ("skipped" if case.find("skipped") is not None else
                           "failed" if case.find("failure") is not None or case.find("error") is not None
                           else "passed")
    return found


def prove(tree, profile, base):
    result = subprocess.run([sys.executable, "-I", RUNNER, "--tree", tree, "--profile", profile,
                             "--base", "refs/remotes/origin/" + base, "--all"],
                            capture_output=True, text=True, timeout=4 * 3600)
    folder = Path(result.stdout.strip().splitlines()[-1].split(" | ")[-1])
    return folder, json.loads((folder / "proof.json").read_text())


def summarize(config, runs):
    """Compare runs case by case and against the profile's expected cases."""
    checks, draft = [], json.loads(json.dumps(config))
    for index, check in enumerate(config["checks"]):
        if check.get("on", ["ready"]) == ["edit"]:
            continue
        rows = [next((r for r in proof["checks"] if r["name"] == check["name"]), None) for _, proof in runs]
        entry = dict(name=check["name"], kind=check["kind"],
                     statuses=[r["status"] if r else "not run" for r in rows],
                     seconds=[r["seconds"] if r else None for r in rows])
        if "cases" in check:
            seen = {}
            for (folder, proof), row in zip(runs, rows):
                if not row:
                    continue
                position = proof["checks"].index(row)
                try:
                    for name, outcome in case_outcomes(check["kind"], folder / f"{position}.out").items():
                        seen.setdefault(name, []).append(outcome)
                except (OSError, ValueError, KeyError, TypeError, ET.ParseError) as error:
                    entry.setdefault("unreadable", []).append(f"{folder}: {error}")
            expected = set(check["cases"])
            entry["flaky"] = sorted(n for n, o in seen.items() if "passed" in o and "failed" in o)
            entry["failing"] = sorted(n for n, o in seen.items() if "failed" in o and "passed" not in o)
            entry["skipped"] = sorted(n for n, o in seen.items() if set(o) == {"skipped"})
            entry["missing"] = sorted(expected - set(seen))
            entry["new"] = sorted(set(seen) - expected)
            if seen and (entry["missing"] or entry["new"]):
                draft["checks"][index]["cases"] = sorted(seen)
        checks.append(entry)
    return checks, draft


def report_text(workspace, base, head, runs, checks):
    lines = [f"Loop health for {workspace.name} on {base} at {head[:10]}", ""]
    for n, (folder, proof) in enumerate(runs, 1):
        lines.append(f"Run {n}: {proof['status']} in {proof['seconds']:.0f}s ({folder})")
    for c in checks:
        lines.append(f"- {c['name']}: {' / '.join(c['statuses'])}")
        for key, label in (("failing", "fails every run"), ("flaky", "flaky"),
                           ("missing", "in profile, not run"), ("new", "ran, not in profile")):
            for name in c.get(key, []):
                lines.append(f"    {label}: {name}")
        if c.get("skipped"):
            lines.append(f"    skipped every run: {len(c['skipped'])} cases, for example {c['skipped'][0]}")
        for problem in c.get("unreadable", []):
            lines.append(f"    unreadable report: {problem}")
    return "\n".join(lines) + "\n"


def health(workspace, night, out, runs_wanted):
    projects = json.loads(POLICY.read_text())
    project = projects[str(workspace)]
    entry = project["default"]
    profile = Path(entry["profile"])
    raw = profile.read_bytes()
    if hashlib.sha256(raw).hexdigest() != entry["sha256"]:
        raise ValueError("profile changed since review: " + str(profile))
    tree = checkout(workspace, project, night)
    base = night["base"]
    git(tree, "fetch", "--quiet", "origin", f"+refs/heads/{base}:refs/remotes/origin/{base}", timeout=300)
    git(tree, "checkout", "--quiet", "--detach", "refs/remotes/origin/" + base)
    head = git(tree, "rev-parse", "HEAD")
    for argv in night.get("prepare", []):
        step = subprocess.run(argv, cwd=tree, capture_output=True, text=True, timeout=3600, stdin=subprocess.DEVNULL)
        if step.returncode:
            raise ValueError(f"prepare step failed ({' '.join(argv)}): {step.stderr.strip()[-500:]}")
    runs = [prove(tree, profile, base) for _ in range(runs_wanted)]
    checks, draft = summarize(json.loads(raw), runs)
    healthy = all(p["status"] == "PASS" for _, p in runs) and not any(
        c.get(k) for c in checks for k in ("flaky", "failing", "skipped", "missing", "new"))
    out.mkdir(mode=0o700, parents=True, exist_ok=True)
    report = dict(workspace=str(workspace), base=base, head=head, healthy=healthy,
                  runs=[dict(folder=str(f), status=p["status"], seconds=p["seconds"]) for f, p in runs],
                  checks=checks, draft=None)
    if draft != json.loads(raw):
        (out / "profile.draft.json").write_text(json.dumps(draft, indent=2) + "\n")
        report["draft"] = str(out / "profile.draft.json")
    (out / "report.md").write_text(report_text(workspace, base, head, runs, checks))
    (out / "report.json").write_text(json.dumps(report, indent=2) + "\n")
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=Path.home() / ".config/test-lab/nightly.json")
    parser.add_argument("--workspace", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--runs", type=int, default=2)
    args = parser.parse_args()
    workspace = args.workspace.resolve()
    night = json.loads(args.config.read_text())[str(workspace)]
    report = health(workspace, night, args.out, max(1, args.runs))
    print(json.dumps(dict(healthy=report["healthy"], report=str(args.out / "report.md"), draft=report["draft"])))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as error:
        print(json.dumps(dict(error=str(error))))
        sys.exit(2)
