#!/usr/bin/env python3
"""Convert a Jira accessibility map into the assessment's --findings format.

  jira_findings.py <jira-map.json> <findings.json> [--browse https://velir.atlassian.net/browse/]

Input rows carry key, summary, status, open, relevant, criteria, pages, component,
detectability and axe_rules. Relevant issues are kept, open and closed. A closed one carries
"status_category": "done": the report matches it to root causes, so a defect that comes back shows
as a possible regression, but it is never counted as an open issue. Each finding is marked
"decides": false: a ticket is matched to report rows and root causes and shown to the
judgment step, but it never decides a criterion's status. That keeps the Jira list usable
as an answer key for the validation section.
"""
import argparse
import json
import sys
from pathlib import Path

DEFAULT_BROWSE = "https://velir.atlassian.net/browse/"


def convert(rows, browse=DEFAULT_BROWSE):
    out = []
    for row in rows:
        if not row.get("relevant"):
            continue
        criteria = sorted(set(row.get("criteria") or []) | set(row.get("other_criteria") or []),
                          key=lambda s: [int(p) for p in s.split(".")])
        out.append({
            "key": row["key"], "summary": row.get("summary", ""), "status": row.get("status", "Open"),
            "criteria": criteria, "pages": [p for p in row.get("pages") or [] if str(p).startswith("/")],
            "component": row.get("component", ""), "detectability": row.get("detectability", ""),
            "axe_rules": list(row.get("axe_rules") or []), "url": browse + row["key"] if browse else None,
            "source": "jira", "decides": False,
            **({} if row.get("open") else {"status_category": "done"}),
        })
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("jira_map")
    ap.add_argument("out")
    ap.add_argument("--browse", default=DEFAULT_BROWSE, help="issue link prefix; empty for no links")
    a = ap.parse_args(argv)
    rows = json.loads(Path(a.jira_map).read_text())
    findings = convert(rows, a.browse)
    Path(a.out).write_text(json.dumps(findings, indent=1) + "\n")
    closed = sum(f.get("status_category") == "done" for f in findings)
    print(f"{len(findings)} relevant issues ({len(findings) - closed} open, {closed} closed) of {len(rows)} -> {a.out}",
          file=sys.stderr)


if __name__ == "__main__":
    main()
