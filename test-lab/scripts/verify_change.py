#!/usr/bin/env python3
"""Run an explicitly selected local verification profile. See test-lab/references/verify-change.md."""
import argparse
import datetime as dt
import fcntl
import fnmatch
import hashlib
import json
import math
import os
from pathlib import Path
import signal
import re
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET

CODES = {"PASS": 0, "FAIL": 1, "UNVERIFIED": 2, "PARTIAL": 3}
ERRORS = (OSError, ValueError, TypeError, KeyError, AttributeError, ET.ParseError,
          subprocess.SubprocessError)


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def digest(path):
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def git(root, *args):
    return subprocess.check_output(["git", "-C", str(root), *args], timeout=15).decode().rstrip("\n")


def snapshot(root, base, profile):
    head = git(root, "rev-parse", "HEAD")
    target = git(root, "rev-parse", "--verify", "--end-of-options", base + "^{commit}")
    fork = git(root, "merge-base", target, head)
    # A local revert can erase the entire net diff during a regression replay.
    diff = ("diff", "--no-renames", "--name-only", "-z")
    tracked = git(root, *diff, fork, head, "--") + git(root, *diff, head, "--")
    extra = git(root, "ls-files", "--others", "--exclude-standard", "-z")
    files = sorted(set((tracked + extra).split("\0")) - {""})
    return dict(root=str(root), head=head, base=target, fork=fork, files=files,
                dirty=bool(extra or git(root, "status", "--porcelain", "-uno")),
                profile=digest(profile), runner=digest(Path(__file__)))


def strings(value):
    return isinstance(value, list) and value and all(isinstance(s, str) and s for s in value)


def select(config, files, event="ready", everything=False):
    """Checks that run on event for these files, or every one for event. Only ready checks count towards coverage."""
    require(set(config) == {"checks"} and isinstance(config["checks"], list), "expected checks list")
    selected, names, uncovered = [], set(), set(files)
    for index, check in enumerate(config["checks"]):
        require(not set(check) - {"name", "paths", "argv", "timeout", "kind", "cases", "on",
                                  "cwd", "inputs", "hint", "expect", "artifacts", "observe_after",
                                  "compare", "quarantine"}, "unknown check option")
        name, kind = check["name"], check["kind"]
        require(isinstance(name, str) and name and name not in names, "invalid or duplicate check")
        names.add(name)
        require(kind in ("command", "preflight", "playwright", "junit", "assert"), "unknown check kind")
        require(strings(check["paths"]) and strings(check["argv"]), "expected paths and argv lists")
        on = check.get("on", ["ready"])
        require(strings(on) and set(on) <= {"edit", "ready"} and len(on) == len(set(on)), "invalid on events")
        # Edit checks give quick feedback on one file; they never produce a receipt.
        require("edit" not in on or (kind in ("command", "preflight") and not any(
            "{base}" in a or "{evidence}" in a for a in check["argv"])), "edit checks must be plain commands or preflights")
        require("ready" not in on or not any("{file}" in a for a in check["argv"]), "{file} is for edit-only checks")
        require(isinstance(check.get("hint", ""), str), "invalid hint")
        require(isinstance(check.get("inputs", {}), dict) and
                all(path and isinstance(value, str) and re.fullmatch("[0-9a-f]{64}", value)
                    for path, value in check.get("inputs", {}).items()), "invalid input digest")
        if "artifacts" in check:
            require(kind == "playwright" and strings(check["artifacts"]), "expected browser artifact patterns")
        timeout = check.get("timeout", 60)
        require(type(timeout) in (int, float) and math.isfinite(timeout) and 0 < timeout <= 3600,
                "invalid timeout")
        if kind == "assert":
            require(isinstance(check.get("expect"), str) and check["expect"].strip(), "empty expectation")
        else:
            require("expect" not in check, "expect requires assert")
        if kind in ("playwright", "junit"):
            cases = check["cases"]
            require(strings(cases) and len(cases) == len(set(cases)), "expected unique test names")
        else:
            require("cases" not in check, "cases require a test reporter")
        if "compare" in check:
            require(check["compare"] == "base" and kind in ("assert", "junit", "playwright") and "edit" not in on,
                    "only a ready assert, junit or playwright check compares with the base")
        quarantined(check, check.get("cases", []))
        if "observe_after" in check:
            previous = config["checks"][index - 1]
            require(index > 0 and kind == "assert" and previous["kind"] == "playwright"
                    and previous["name"] == check["observe_after"]
                    and previous["paths"] == check["paths"],
                    "observer must immediately follow its named browser check with identical paths")
        matched = {f for f in files if any(fnmatch.fnmatchcase(f, p) for p in check["paths"])}
        if (matched or everything) and event in on:
            selected.append(check)
            if kind not in ("preflight", "command") and "observe_after" not in check:
                uncovered -= matched
    return selected, sorted(uncovered)


QUARANTINE_DAYS = 30


def quarantined(check, cases, today=None):
    """{case: end date} for cases set aside today. A set-aside case needs a reason and ends within 30 days."""
    today, active = today or dt.date.today(), {}
    rows = check.get("quarantine", [])
    require(isinstance(rows, list) and (not rows or check["kind"] in ("junit", "playwright")), "invalid quarantine")
    for row in rows:
        require(isinstance(row, dict) and set(row) == {"case", "until", "why"} and row["case"] in cases
                and isinstance(row["why"], str) and row["why"].strip(), "a quarantine names a case, an end date and why")
        until = dt.date.fromisoformat(row["until"])
        require(until <= today + dt.timedelta(days=QUARANTINE_DAYS), "a quarantine ends within 30 days: " + row["case"])
        if today <= until:
            active[row["case"]] = row["until"]
    return active


def fingerprint(text, root=""):
    """An error message without what differs between two sites or runs: colours, hosts, the checkout folder and timings.

    Page addresses stay: landing on another page is another failure."""
    text = re.sub(r"\x1b\[[0-9;]*m", "", str(text))
    text = re.sub(r"https?://[^/\s\"']+", "SITE", text)
    for place in sorted({str(root), os.path.realpath(root)} if root else (), key=len, reverse=True):
        text = re.sub(re.escape(place) + r"(?![\w.-])", "TREE", text)
    text = re.sub(r"/(?:private/)?var/folders/[\w.+/-]+", "TEMPORARY", text)
    text = re.sub(r"\d+(?:\.\d+)?\s*m?s\b", "TIME", text)
    return hashlib.sha256(text.encode()).hexdigest()


def failing_cases(check, code, output, root=""):
    """{case: fingerprint} of what failed, or None when the failure is not one that can be compared.

    A case that did not run is never comparable: two sites that both skip everything have proven nothing."""
    kind = check["kind"]
    if kind == "assert":
        return {check["name"]: digest(output)} if code == 0 and output.stat().st_size else None
    failed, ran = {}, []
    if kind == "playwright":
        report = json.loads(output.read_bytes())
        if code != 1 or report["errors"]:
            return None
        for name, test in playwright_cases(report):
            ran.append(name)
            results = test["results"]
            if test["expectedStatus"] != "passed" or len(results) != 1 or results[0]["status"] == "skipped":
                return None
            if results[0]["status"] == "passed":
                continue
            # A page that renders to the very same image as on the base has not changed.
            shot = next((a["path"] for a in results[0].get("attachments") or []
                         if a.get("name", "").endswith("-actual.png") and a.get("path")), None)
            failed[name] = "image:" + digest(Path(shot)) if shot else \
                "error:" + fingerprint([e.get("message", "") for e in results[0].get("errors") or []], root)
    else:
        if code not in (1, 2):
            return None
        for case in ET.parse(output).getroot().iter("testcase"):
            name = case.attrib["classname"] + "/" + case.attrib["name"]
            ran.append(name)
            if case.find("skipped") is not None:
                return None
            bad = [e for tag in ("failure", "error") for e in case.findall(tag)]
            if bad:
                failed[name] = "error:" + fingerprint([e.get("type", "") + (e.text or "") for e in bad], root)
    if sorted(ran) != sorted(check["cases"]) or not failed or len(failed) == len(ran):
        return None
    return failed


def judge(check, code, output, base=None, today=None, root=""):
    """Sort a failed check's cases into new, also on the base, and set aside. None when they cannot be compared."""
    if not check.get("compare") and not check.get("quarantine"):
        return None
    try:
        failed = failing_cases(check, code, output, root)
    except ERRORS:
        return None
    if failed is None:
        return None
    before = {}
    if base and check.get("compare"):
        proof = json.loads((base / "proof.json").read_text())
        index = next((i for i, row in enumerate(proof["checks"]) if row["name"] == check["name"]), None)
        if index is not None and proof["checks"][index]["code"] is not None:
            out = base / f"{index}.out"
            require(digest(out) == proof["checks"][index]["logs"][out.name], "base evidence changed")
            try:
                before = failing_cases(check, proof["checks"][index]["code"], out, proof["state"]["root"]) or {}
            except ERRORS:
                before = {}
    aside = quarantined(check, check.get("cases", []), today)
    known = sorted(n for n, mark in failed.items() if before.get(n) == mark)
    held = sorted(n for n in failed if n in aside and n not in known)
    return dict(new=sorted(set(failed) - set(known) - set(held)), known=known,
                quarantined={n: aside[n] for n in held})


def baselines(state):
    return Path.home() / ".local/state/test-lab/baselines" / state["profile"] / state["runner"]


def with_baseline(state, config):
    """Name the base commit's own full run in the state, so a receipt is tied to what it was compared with."""
    if not state.get("all") and any(c.get("compare") for c in config["checks"]):
        pointer = baselines(state) / state["fork"]
        state["baseline"] = pointer.read_text() if pointer.exists() else None
    return state


def playwright_cases(suite):
    for spec in suite.get("specs", []):
        for test in spec["tests"]:
            yield test["projectName"] + "/" + spec["title"], test
    for child in suite.get("suites", []):
        yield from playwright_cases(child)


def assess(check, code, output):
    kind = check["kind"]
    if code is None or code < 0 or code in (126, 127) or (kind in ("preflight", "assert") and code == 2):
        return "UNVERIFIED"
    if code == 3 and kind == "assert" and output.read_bytes().startswith(b"PARTIAL | "):
        return "PARTIAL"
    if code:
        return "FAIL"
    if kind == "assert":
        return "PASS" if output.read_text().strip() == check["expect"].strip() else "FAIL"
    if kind == "playwright":
        report = json.loads(output.read_bytes())
        require(report["errors"] == [], "runner errors")
        found = []
        for name, test in playwright_cases(report):
            require(test["expectedStatus"] == "passed" and test["status"] == "expected"
                    and len(test["results"]) == 1 and test["results"][0]["status"] == "passed",
                    "skipped, retried or unsuccessful case: " + name)
            found.append(name)
        require(report["stats"]["expected"] == len(found) and
                all(report["stats"][key] == 0 for key in ("skipped", "flaky", "unexpected")),
                "inconsistent Playwright totals")
    elif kind == "junit":
        report = ET.parse(output).getroot()
        require(report.tag in ("testsuites", "testsuite") and list(report.iter("testsuite")),
                "invalid JUnit report")
        for suite in report.iter():
            if suite.tag != "testsuite" and not (suite.tag == "testsuites" and "tests" in suite.attrib):
                continue
            require(int(suite.get("tests", "-1")) == len(list(suite.iter("testcase"))) and
                    all(int(suite.get(k, "0")) == 0 for k in ("errors", "failures", "skipped")),
                    "inconsistent JUnit totals")
        found = []
        for case in report.iter("testcase"):
            require(all(case.find(tag) is None for tag in ("failure", "error", "skipped")),
                    "unsuccessful JUnit case")
            found.append(case.attrib["classname"] + "/" + case.attrib["name"])
    else:
        return "PASS"
    require(sorted(found) == sorted(check["cases"]), "executed cases differ from expected cases")
    return "PASS"


def inputs(root, check):
    for file, expected in check.get("inputs", {}).items():
        require(digest(root / file) == expected, "input changed: " + file)


def artifacts(folder, index):
    directory = folder / f"{index}.artifacts"
    return {str(path.relative_to(folder)): digest(path)
            for path in directory.rglob("*") if path.is_file() and not path.is_symlink()}


def required_artifacts(check, folder, index, files):
    for pattern in check.get("artifacts", []):
        if not any(fnmatch.fnmatchcase(name, f"{index}.artifacts/{pattern}") and
                   (folder / name).stat().st_size > 0 for name in files):
            # Playwright writes diffs and traces only for failing cases, so a pattern that
            # matches only those can never be satisfied by a passing run.
            raise ValueError("missing browser artifact: " + pattern +
                             " (the test must write it on every run, including passing ones)")


def command(check, folder, index, fork):
    argv = [arg.replace("{base}", fork).replace("{evidence}", str(folder)) for arg in check["argv"]]
    if check["kind"] == "playwright":
        require(not any(arg.startswith(("--ignore-snapshots", "--update-snapshots", "-u", "--output", "--reporter", "--trace"))
                        for arg in argv), "snapshot overrides forbidden")
        argv += ["--reporter=json", "--update-snapshots=none", "--fail-on-flaky-tests",
                 "--trace=retain-on-failure", "--output", str(folder / f"{index}.artifacts")]
    return argv


def invoke(root, check, folder, index, fork, base=None):
    argv = command(check, folder, index, fork)
    cwd = (root / check.get("cwd", ".")).resolve()
    require(cwd.is_relative_to(root), "working directory outside project")
    out, err = folder / f"{index}.out", folder / f"{index}.err"
    start = time.monotonic()
    row = dict(name=check["name"], argv=argv, code=None, status="UNVERIFIED")
    with out.open("xb") as stdout, err.open("xb") as stderr:
        try:
            inputs(root, check)
            process = subprocess.Popen(argv, cwd=cwd, start_new_session=True, stdin=subprocess.DEVNULL,
                                       stdout=stdout, stderr=stderr)
            try:
                row["code"] = process.wait(timeout=check.get("timeout", 60))
            except BaseException:
                try:
                    os.killpg(process.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                process.wait()
                raise
            inputs(root, check)
            row["status"] = assess(check, row["code"], out)
            sorted_out = judge(check, row["code"], out, base, root=root) if row["status"] == "FAIL" else None
            if sorted_out:
                row.update(sorted_out)
                if not sorted_out["new"]:
                    row["status"] = "PASS"
            if row["code"] in (1, 2, 3):
                # Only explicit, single-line diagnostics may leave the private log.
                with out.open(errors="replace") as stream:
                    for line in stream:
                        if line.startswith(("UNVERIFIED | ", "FAIL | ", "PARTIAL | ")):
                            row["detail"] = "".join(c for c in line[:200] if c.isprintable())
                            break
        except ERRORS as exc:
            row["reason"] = str(exc)
    row["seconds"] = round(time.monotonic() - start, 3)
    row["artifacts"] = artifacts(folder, index)
    if row["status"] == "PASS":
        try:
            required_artifacts(check, folder, index, row["artifacts"])
        except ValueError as error:
            row.update(status="UNVERIFIED", reason=str(error))
    row["logs"] = {p.name: digest(p) for p in (out, err)}
    return row


def extra_evidence(folder):
    # Helpers may share observations between checks, for example a log cursor.
    return {p.name: digest(p) for p in folder.iterdir()
            if p.is_file() and p.name != "proof.json" and not re.fullmatch(r"\d+\.(out|err)", p.name)}


def verify(folder, state, selected, uncovered):
    folder = folder.resolve()
    proof = json.loads((folder / "proof.json").read_text())
    require(not state["dirty"] and selected and not uncovered and proof["state"] == state,
            "stale, dirty or incomplete scope")
    require(proof["status"] == "PASS" and len(proof["checks"]) == len(selected), "incomplete proof")
    require(proof["extra"] == extra_evidence(folder), "shared evidence changed")
    base = Path(state["baseline"]) if state.get("baseline") else None
    for i, (row, check) in enumerate(zip(proof["checks"], selected)):
        inputs(Path(state["root"]), check)
        excused = bool(row.get("known") or row.get("quarantined"))
        require(row["name"] == check["name"] and row["status"] == "PASS" and (row["code"] == 0 or excused),
                "missing successful check")
        require(row["argv"] == command(check, folder, i, state["fork"]), "command changed")
        require(row["artifacts"] == artifacts(folder, i), "artifacts changed")
        required_artifacts(check, folder, i, row["artifacts"])
        for ext in ("out", "err"):
            path = folder / f"{i}.{ext}"
            require(digest(path) == row["logs"][path.name], "evidence changed")
        if excused:
            # Judged again from the logs, so an ended quarantine or a changed base run no longer excuses anything.
            again = judge(check, row["code"], folder / f"{i}.out", base, root=state["root"])
            require(again and not again["new"], "a failure is no longer excused: " + check["name"])
        else:
            require(assess(check, 0, folder / f"{i}.out") == "PASS", "invalid result")


def delivery_history(state):
    # Dirty red replays must never contaminate evidence for the committed tree.
    key = hashlib.sha256(json.dumps(state, sort_keys=True).encode()).hexdigest()
    return Path.home() / ".local/state/test-lab/history" / key


def check_delivery(folder, state):
    history = delivery_history(state)
    require((history / "latest").read_text() == str(folder.resolve()),
            "a newer attempt exists for this checkout and profile")
    if (history / "failed").exists():
        raise ValueError("conflicting clean results, investigate " + (history / "failed").read_text())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tree", default=".")
    parser.add_argument("--profile", required=True, type=Path)
    parser.add_argument("--base", required=True)
    parser.add_argument("--verify", type=Path, help="recheck a previous run directory, or latest, without executing checks")
    parser.add_argument("--all", action="store_true",
                        help="run every ready check whatever changed, for a health run; never valid for delivery")
    parser.add_argument("--delivery", action="store_true",
                        help="require the latest receipt and no conflicting clean failure")
    args = parser.parse_args()
    require(not args.delivery or args.verify, "--delivery requires --verify")
    require(not (args.delivery and args.all), "--all is never delivery evidence")
    root = Path(git(args.tree, "rev-parse", "--show-toplevel"))
    state = snapshot(root, args.base, args.profile)
    if args.all:
        # A different state, so a health run can never be presented as delivery evidence.
        state["all"] = True
    raw = args.profile.read_bytes()
    require(hashlib.sha256(raw).hexdigest() == state["profile"], "profile changed")
    selected, uncovered = select(json.loads(raw), state["files"], everything=args.all)
    with_baseline(state, json.loads(raw))
    if args.verify == Path("latest"):
        # The most recent attempt for exactly this checkout, commit, target, profile and runner.
        args.verify = Path((delivery_history(state) / "latest").read_text())
    if args.verify:
        verify(args.verify, state, selected, uncovered)
        if args.delivery:
            check_delivery(args.verify, state)
        print("PASS | recorded checks still match this checkout and profile")
        return 0
    parent = Path.home() / ".local/state/test-lab/runs"
    require(not parent.resolve().is_relative_to(root), "proof directory inside project")
    parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    folder = Path(tempfile.mkdtemp(dir=parent)).resolve()
    if state["dirty"]:
        return run(root, args, state, selected, uncovered, folder)
    history = delivery_history(state)
    history.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (history / "lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        # Invalidate earlier passes before any command runs, even if interrupted.
        (history / "starting").write_text(str(folder))
        (history / "starting").replace(history / "latest")
        return run(root, args, state, selected, uncovered, folder, history)


def names(items, most=3):
    items = list(items)
    return ", ".join(items[:most]) + (f" and {len(items) - most} more" if len(items) > most else "")


def verdict(check, row, state):
    """One sentence that says what failed, then what to do. Case names come from the profile, never from a log."""
    if "new" in row:
        said = f"{len(row['new'])} new failure{'s' * (len(row['new']) != 1)} ({names(row['new'])})"
        if row["known"]:
            said += f", plus {len(row['known'])} the base commit also has"
    elif row["status"] == "UNVERIFIED":
        said = "could not run: " + (row.get("reason") or "the check is not ready")
    elif check["kind"] == "assert" and row["code"] == 0:
        said = "the result is not what the profile expects"
    else:
        said = "failed" if row["code"] is None else f"failed with exit code {row['code']}"
    if check.get("compare") and not state.get("all") and not state.get("baseline"):
        said += "; the base commit has no run to compare with"
    return f"{check['name']}: {said}." + (f" Next: {check['hint']}" if check.get("hint") else "")


def passed(rows):
    known = [n for row in rows for n in row.get("known", [])]
    aside = [n for row in rows for n in row.get("quarantined", {})]
    return f"{len(rows)} check{'s' * (len(rows) != 1)} passed" + \
        (f"; also failing on the base commit: {names(known)}" if known else "") + \
        (f"; {len(aside)} set aside: " + names(aside) if aside else "")


def run(root, args, state, selected, uncovered, folder, history=None):
    observed = dt.datetime.now(dt.timezone.utc).isoformat().replace("+00:00", "Z")  # when the tree was read
    branch = git(root, "branch", "--show-current")
    proof = dict(state=state, checks=[], uncovered=uncovered, branch=branch,
                 planned=[c["name"] for c in selected], status="UNVERIFIED")
    start = time.monotonic()
    reason = "no checks selected"
    failed = False
    for index, check in enumerate(selected):
        row = invoke(root, check, folder, index, state["fork"],
                     Path(state["baseline"]) if state.get("baseline") else None)
        proof["checks"].append(row)
        print(row["status"], row["name"], row["seconds"], "s", flush=True)
        if row.get("detail"):
            print(row["detail"])
        if failed and not args.all:
            # Keep the browser verdict and log location even if the observer fails.
            break
        if row["status"] != "PASS":
            if not failed:
                proof["status"] = row["status"]
                reason = verdict(check, row, state)
            # A health run records every check, unless the environment itself is not ready.
            if args.all and check["kind"] != "preflight":
                failed = True
                continue
            if index + 1 < len(selected) and selected[index + 1].get("observe_after") == check["name"]:
                failed = True
                continue
            break
    else:
        if selected and not failed:
            if uncovered or state["dirty"]:
                proof["status"] = "PARTIAL"
                reason = "; ".join((["uncommitted changes"] if state["dirty"] else []) + (
                    [f"no check covers {len(uncovered)} changed files: " + names(uncovered)] if uncovered else []))
            else:
                proof["status"], reason = "PASS", passed(proof["checks"])
    for check in selected[:len(proof["checks"])]:
        try:
            inputs(root, check)
        except ERRORS as error:
            proof["status"], reason = "UNVERIFIED", str(error)
            break
    fresh = dict(snapshot(root, args.base, args.profile),
                 **{k: state[k] for k in ("all", "baseline") if k in state})
    if fresh != state:
        proof["status"], reason = "UNVERIFIED", "checkout or profile changed during run"
    proof.update(seconds=round(time.monotonic()-start, 3), reason=reason, extra=extra_evidence(folder))
    if history is not None:
        conflict = history / "failed"
        if proof["status"] == "FAIL":
            conflict.write_text(str(folder))
        elif proof["status"] == "PASS" and conflict.exists():
            proof["prior_failure"] = conflict.read_text()
            print("Delivery withheld | conflicting clean result |", proof["prior_failure"])
    (folder / "proof.tmp").write_text(json.dumps(proof, indent=2) + "\n")
    (folder / "proof.tmp").replace(folder / "proof.json")
    if state.get("all") and not state["dirty"] and len(proof["checks"]) == len(selected) \
            and proof["status"] in ("PASS", "FAIL"):
        # The first complete run of a commit is what its branches compare with; a later one does not move the mark.
        pointer = baselines(state) / state["head"]
        pointer.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        if not pointer.exists():
            pointer.write_text(str(folder))
    publish_live(root, state, proof, folder, observed)
    print(proof["status"], "|", reason, "|", folder)
    return CODES[proof["status"]]


def workspace_for(root):
    """The enrolled workspace this checkout belongs to, from the test-lab policy file."""
    try:
        policy = json.loads((Path.home() / ".config/test-lab/projects.json").read_text())
    except (OSError, ValueError):
        return None
    root = str(root)
    for workspace, entry in policy.items():
        trees = {b.get("tree") for b in (entry.get("branches") or {}).values() if isinstance(b, dict)}
        if root in trees or root == workspace or root.startswith(workspace.rstrip("/") + "/"):
            return workspace
    return None


def publish_live(root, state, proof, folder, observed):
    """Tell Loops about this proof as it finishes. Never fails the run: with no bus, the importer backfills."""
    if state.get("all") or not proof.get("branch"):
        return
    try:
        sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "hooks"))
        from loops_emit import emit
    except ImportError:
        return
    workspace = workspace_for(root)
    if workspace:
        status = proof["status"]
        emit("proof.finished", workspace, proof["branch"],
             {"status": status, "held": status != "PASS", "detail": str(proof.get("reason") or "")[:200],
              "ref": folder.name, "receipt": folder.name, "sha": state.get("head") or "", "live": True,
              "observed_at": observed}, "mac/test-lab-proof")


if __name__ == "__main__":
    try:
        sys.exit(main())
    except ERRORS as error:
        print("UNVERIFIED |", error, file=sys.stderr)
        sys.exit(2)
