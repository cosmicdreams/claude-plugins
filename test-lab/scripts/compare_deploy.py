"""Compare paired local Drupal deployment inventories without exposing settings."""
import argparse
import hashlib
import io
import json
from pathlib import Path, PurePosixPath
import re
import subprocess
import sys


def require(ok, message):
    if not ok:
        raise ValueError(message)


def differences(a, b):
    return {key for key in a.keys() | b.keys() if a.get(key) != b.get(key)}


def pair(rows, revision, snapshot):
    first, second = rows
    for n, row in enumerate(rows, 1):
        require(row["attempt"] == n and row["revision"] == revision, "wrong attempt or revision")
        require(row["snapshot"] == snapshot, "wrong database snapshot")
        require(row["site"]["bootstrap"] == "Successful", "site bootstrap failed")
        require(row["project"] and row["project"] == first["project"] and row["site"] == first["site"],
                "project or site changed between attempts")
        for phase in ("before", "after"):
            entries = row[phase]
            require(isinstance(entries, dict) and "system.site.yml" in entries, "missing site inventory")
            for name, digest in entries.items():
                path = PurePosixPath(name)
                require(not path.is_absolute() and ".." not in path.parts and str(path) == name
                        and path.suffix == ".yml" and re.fullmatch("[0-9a-f]{64}", digest),
                        "invalid inventory entry")
    require(first["after"] == second["before"], "state changed between rehearsals")
    return differences(first["after"], second["after"])


def compare(base, candidate, revisions, snapshot, expected, protected):
    require(revisions[0] != revisions[1], "identical Git revisions")
    require(re.fullmatch("[0-9a-f]{64}", snapshot), "invalid snapshot digest")
    unstable = pair(base, revisions[0], snapshot) | pair(candidate, revisions[1], snapshot)
    left, right = base[0], candidate[0]
    steps = left.get("steps")
    require(all(row.get("steps") == steps for row in (*base, *candidate)),
            "deployment steps differ between rehearsals")
    if steps is not None:
        require(isinstance(steps, list) and steps and all(isinstance(s, str) and s for s in steps),
                "invalid deployment steps")
    require(left["project"] != right["project"], "projects must be isolated")
    for field in ("site", "db-name"):
        require(left["site"][field] == right["site"][field], "site or database mismatch")
    initial = left["before"]
    require(initial == right["before"], "different starting configuration")
    old, new = left["after"], right["after"]
    base_delta = differences(initial, old)
    candidate_delta = differences(initial, new)
    effect = differences(old, new)
    shared = (base_delta & candidate_delta) - effect
    for key in protected:
        require(key in initial, "protected object missing from input: " + key)
    return {
        "base_changes": sorted(base_delta),
        "candidate_changes": sorted(candidate_delta),
        "shared_drift": sorted(shared),
        "branch_effect": sorted(effect),
        "unexpected": sorted(effect - expected.keys()),
        "unconfirmed": sorted(expected.keys() - effect),
        "wrong_value": sorted(key for key, digest in expected.items() if new.get(key) != digest),
        "protected_changes": sorted(set(protected) & (base_delta | candidate_delta | unstable)),
        "unstable": sorted(unstable),
    }


def git(*args):
    return subprocess.check_output(["git", *args], timeout=30)


def expected_config(base, head, directory):
    directory_path = PurePosixPath(directory)
    require(directory_path.parts and not directory_path.is_absolute() and
            ".." not in directory_path.parts and str(directory_path) == directory.rstrip("/"),
            "expected a repository-relative config directory")
    prefix = str(directory_path) + "/"
    paths = git("diff", "--name-only", "-z", "--no-renames", base, head, "--", prefix)
    present = {}
    for entry in git("ls-tree", "-rz", head, "--", prefix).split(b"\0"):
        if entry:
            metadata, path = entry.split(b"\t", 1)
            present[path] = metadata.split()[2]
    require((prefix + "system.site.yml").encode() in present, "config directory lacks system.site.yml")
    changed = [path for path in paths.split(b"\0") if path.endswith(b".yml")]
    # Read the committed blobs in one process, including any paths containing spaces.
    ids = b"".join(present[path] + b"\n" for path in changed if path in present)
    blobs = io.BytesIO(subprocess.check_output(["git", "cat-file", "--batch"], input=ids, timeout=30))
    expected = {}
    for path in changed:
        name = path.decode()
        require(name.startswith(prefix), "run from the repository root")
        digest = None
        if path in present:
            oid, kind, size = blobs.readline().split()
            require(oid == present[path] and kind == b"blob", "wrong Git object")
            content = blobs.read(int(size))
            require(len(content) == int(size) and blobs.read(1) == b"\n", "truncated Git object")
            digest = hashlib.sha256(content).hexdigest()
        expected[name[len(prefix):]] = digest
    return expected


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", required=True)
    parser.add_argument("--snapshot", required=True)
    parser.add_argument("--config", required=True)
    parser.add_argument("--protect", action="append", default=[])
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("inventory", type=Path)
    args = parser.parse_args()
    require(not git("rev-parse", "--show-prefix").strip(), "run from the repository root")
    revisions = [git("rev-parse", "--verify", "--end-of-options", ref + "^{commit}").decode().strip()
                 for ref in (args.base, "HEAD")]
    expected = expected_config(*revisions, args.config)
    rows = [[json.loads((args.inventory / f"{role}{n}.json").read_bytes()) for n in (1, 2)]
            for role in ("base", "candidate")]
    report = compare(*rows, revisions, args.snapshot, expected, args.protect)
    with args.report.open("x") as stream:
        json.dump(dict(revisions=revisions, snapshot=args.snapshot, **report), stream, indent=2)
    failures = [key for key in ("unexpected", "wrong_value", "protected_changes", "unstable")
                if report[key]]
    if failures:
        print("FAIL | " + ", ".join(f"{key}={len(report[key])}" for key in failures))
        return 1
    if report["shared_drift"] or report["unconfirmed"]:
        print(f"PARTIAL | shared drift={len(report['shared_drift'])}, "
              f"unconfirmed changes={len(report['unconfirmed'])}")
        return 3
    print("paired deploy matches")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (ValueError, KeyError, TypeError, OSError, subprocess.SubprocessError) as error:
        print("UNVERIFIED |", error)
        sys.exit(2)
