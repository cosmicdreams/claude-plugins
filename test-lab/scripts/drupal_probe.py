"""Read-only checks for a local DDEV Drupal site with database logging enabled."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys


class Failed(Exception):
    """A measured condition was false."""


def ddev(*args):
    result = subprocess.run(["ddev", *args], text=True, capture_output=True, timeout=45)
    if result.stderr and args[0] != "logs":
        print(result.stderr, file=sys.stderr, end="")
    result.check_returncode()
    return result.stdout.strip(), result.stderr


def project(name):
    data = json.loads(ddev("describe", "-j")[0])["raw"]
    if (data["status"] != "running" or data["name"] != name or
            Path(data["approot"]).resolve() != Path.cwd().resolve() or
            data["primary_url"] != f"https://{name}.ddev.site"):
        raise ValueError("DDEV checkout, name, URL or state mismatch")
    return data["primary_url"]


def check_updates(stdout, stderr):
    if stdout and json.loads(stdout):
        raise Failed("pending Drupal updates")
    if not re.search(r"\[success\]\s+No database updates required\.", stderr):
        raise ValueError("missing explicit update status")


def check_config(raw, expected):
    rows = json.loads(raw)
    if rows == []:
        rows = {}
    if not isinstance(rows, dict):
        raise ValueError("unexpected config status")
    actual = {name: item["state"] for name, item in rows.items() if item["name"] == name}
    if len(actual) != len(rows):
        raise ValueError("config name mismatch")
    if actual != expected:
        changed = sorted(k for k in actual.keys() | expected.keys() if actual.get(k) != expected.get(k))
        raise Failed("unexpected config status: " + ", ".join(changed))


def site(args, url):
    def drush(*command):
        return ddev("drush", "--uri=" + url, *command, "--format=json")

    status = json.loads(drush("status", "--fields=drupal-version,db-name,site,bootstrap")[0])
    if (status["site"], status["db-name"], status["bootstrap"]) != (args.site, args.database, "Successful"):
        raise ValueError("site, database or bootstrap mismatch")
    if status["drupal-version"] != args.version:
        raise Failed("running Drupal version differs from target")
    check_updates(*drush("updatedb:status"))
    check_config(drush("config:status")[0], json.loads(args.drift))
    print("site state matches")


def high_water(url):
    value = ddev("drush", "--uri=" + url, "sql:query",
                 "SELECT COALESCE(MAX(wid),0) FROM watchdog")[0]
    if not value.isdecimal():
        raise ValueError("invalid watchdog cursor")
    return int(value)


def log_lines():
    out, err = ddev("logs", "-t", "--tail", "2000")
    # The DDEV wrapper can split stdout and stderr. A missing anchor is inconclusive.
    lines = [line for line in (out + "\n" + err).splitlines() if line.strip()]
    if not lines or any(not re.match(r"^\d{4}-\d\d-\d\dT", line) for line in lines):
        raise ValueError("unavailable or untimestamped web logs")
    return sorted(lines)


def fingerprint(line):
    return hashlib.sha256(line.encode()).hexdigest()


def scan(lines, anchor):
    hashes = [fingerprint(line) for line in lines]
    if hashes.count(anchor) != 1:
        raise ValueError("web log cursor missing or ambiguous")
    recent = lines[hashes.index(anchor) + 1:]
    errors = [line for line in recent if re.search(
        r"PHP (?:Fatal|Parse|Recoverable fatal) error|Uncaught (?:Error|Exception)|\[php\w*:error\]",
        line, re.I)]
    if errors:
        raise Failed(f"{len(errors)} new web log errors")
    return len(recent)


def classify(raw, known, wid):
    total = latest = None
    counts = {}
    for line in raw.splitlines():
        signature, value = line.split()
        if not value.isdecimal():
            raise ValueError("invalid runtime count")
        if signature == "latest" and latest is None:
            latest = int(value)
        elif signature == "total" and total is None:
            total = int(value)
        elif re.fullmatch("[0-9a-f]{64}", signature) and signature not in counts and int(value):
            counts[signature] = int(value)
        else:
            raise ValueError("invalid runtime signature")
    if latest is None or latest < wid or total is None or total > latest - wid:
        raise ValueError("missing totals or watchdog reset")
    if known and total != sum(counts.values()):
        raise ValueError("incomplete watchdog results")
    if not known and counts:
        raise ValueError("unexpected digest rows")
    unknown = total - sum(count for key, count in counts.items() if key in known)
    if unknown:
        raise Failed(f"{unknown} unexpected watchdog errors")
    return total


def observe(args, url):
    marker = args.evidence / "drupal-cursor.json"
    if args.action == "begin":
        cursor = dict(url=url, web=fingerprint(log_lines()[-1]), wid=high_water(url))
        with marker.open("x") as f:
            json.dump(cursor, f)
        print("runtime cursor recorded")
        return
    cursor = json.loads(marker.read_text())
    wid = cursor["wid"]
    if cursor["url"] != url or type(wid) is not int or wid < 0:
        raise ValueError("site changed or invalid cursor")
    where = f" FROM watchdog WHERE wid > {wid} AND severity <= 3"
    query = ("SELECT 'latest',COALESCE(MAX(wid),0) FROM watchdog "
             "UNION ALL SELECT 'total',COUNT(*)" + where)
    if args.known_error:
        # Optional MySQL/MariaDB mode. Only aggregate digests leave the database.
        query += (" UNION ALL SELECT SHA2(CONCAT_WS('|',type,severity,message,variables),256),"
                  "COUNT(*)" + where + " GROUP BY 1")
    raw = ddev("drush", "--uri=" + url, "sql:query", query)[0]
    rows = scan(log_lines(), cursor["web"])
    count = classify(raw, args.known_error, wid)
    print(f"new web lines={rows}, new watchdog errors={count}", file=sys.stderr)
    if count:
        print(f"PARTIAL | {count} known watchdog errors, inspect the local environment")
        sys.exit(3)
    print("no new runtime errors")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", required=True)
    sub = parser.add_subparsers(dest="action", required=True)
    state = sub.add_parser("site")
    state.add_argument("--database", required=True)
    state.add_argument("--site", required=True)
    state.add_argument("--version", required=True)
    state.add_argument("--drift", default="{}")
    for action in ("begin", "end"):
        action_parser = sub.add_parser(action)
        action_parser.add_argument("evidence", type=Path)
        if action == "end":
            action_parser.add_argument("--known-error", action="append", default=[])
    args = parser.parse_args()
    url = project(args.project)
    if args.action == "site":
        site(args, url)
    else:
        observe(args, url)


if __name__ == "__main__":
    try:
        main()
    except Failed as exc:
        print("FAIL |", exc)
        sys.exit(1)
    except (ValueError, KeyError, TypeError, OSError, subprocess.SubprocessError) as exc:
        print("UNVERIFIED |", exc)
        sys.exit(2)
