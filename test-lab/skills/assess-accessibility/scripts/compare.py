#!/usr/bin/env python3
"""Compare two assessment runs (before and after): root causes and criteria.

Usage: compare.py <before run> <after run> [--out <folder>] [--fail-on new-high]

A run is its folder or its report.json. Writes comparison.md and comparison.json to --out (default:
the after run's folder) and prints the markdown. --fail-on new-high exits 1 when a Critical or High
root cause appears that the before run did not have.

Root causes are matched by id or alias, so a cause whose id changed between runs (an older run, a
different sample) still matches. Fixed means the after run does not report the cause: read it with
the coverage table, because a template the after run did not sample cannot show a fix.

The comparison uses each run's own report.json rather than a recomputation, so a change in method
between runs (crawl size, templates sampled, browsers, manual reviews) shows up in the coverage
table rather than hiding inside the counts.
"""
import argparse
import json
import sys
from pathlib import Path

LABEL = {"not_compliant": "Not compliant", "needs_manual_check": "Needs manual check",
         "compliant": "Compliant", "not_applicable": "Not applicable"}
HIGH = ("Critical", "High")
REACH = ("severity", "pages_affected", "templates_affected")


def compare(before, after):
    b = {r["id"]: r for r in before["criteria"]}
    a = {r["id"]: r for r in after["criteria"]}
    changed, pages = [], []
    for cid, ra in a.items():
        rb = b.get(cid, {})
        if rb.get("status") != ra["status"]:
            changed.append((cid, ra["name"], rb.get("status"), ra["status"]))
        pb, pa = rb.get("pages_affected") or 0, ra.get("pages_affected") or 0
        if pb != pa and (ra["status"] == "not_compliant" or rb.get("status") == "not_compliant"):
            pages.append((cid, ra["name"], pb, pa))
    return changed, pages


def _refs(cause):
    return {cause["id"], *(cause.get("aliases") or [])}


def _brief(c):
    return {k: c.get(k) for k in ("id", "title", "source", "severity", "criteria", "pages_affected", "templates_affected")}


def causes(before, after):
    """Root causes of two reports as fixed, new, still open and changed reach. A cause matches by
    id first, then by any shared alias; each before cause matches at most one after cause."""
    bs, as_ = before.get("root_causes", []), after.get("root_causes", [])
    pair, used = {}, set()
    for how in ("id", "alias"):
        for i, c in enumerate(as_):
            if i in pair:
                continue
            for j, o in enumerate(bs):
                if j in used:
                    continue
                if (how == "id" and o["id"] == c["id"]) or (how == "alias" and _refs(o) & _refs(c)):
                    pair[i] = j
                    used.add(j)
                    break
    set_aside = {x["id"] for x in after.get("suppressed_causes", [])}
    fixed, aside = [], []
    for j, o in enumerate(bs):
        if j not in used:
            (aside if _refs(o) & set_aside else fixed).append(_brief(o))
    new = [_brief(c) for i, c in enumerate(as_) if i not in pair]
    still, reach = [], []
    for i, j in sorted(pair.items()):
        c, o = as_[i], bs[j]
        still.append(_brief(c))
        if any(o.get(k) != c.get(k) for k in REACH):
            reach.append({**_brief(c), "before": {k: o.get(k) for k in REACH}, "after": {k: c.get(k) for k in REACH}})
    return {"fixed": fixed, "new": new, "still_open": still, "changed_reach": reach, "set_aside_in_after": aside,
            "new_high": [c["id"] for c in new if c["severity"] in HIGH]}


def build(before, after):
    changed, pages = compare(before, after)
    return {"site": after.get("site"),
            "before": {"run_date": before.get("run_date"), "baseline": before.get("baseline")},
            "after": {"run_date": after.get("run_date"), "baseline": after.get("baseline")},
            "score": {"before": before["score"], "after": after["score"]},
            "coverage": {"before": before["coverage"], "after": after["coverage"]},
            "criteria": {"status_changes": [{"id": c, "name": n, "before": x, "after": y} for c, n, x, y in changed],
                         "pages_affected": [{"id": c, "name": n, "before": x, "after": y} for c, n, x, y in pages]},
            "root_causes": causes(before, after)}


def _cell(text):
    return str(text).replace("|", "\\|")


def _table(rows):
    lines = ["| Severity | Cause | Criteria | Pages | Templates |", "|---|---|---|---:|---:|"]
    for c in rows:
        lines.append(f"| {c['severity']} | {_cell(c['title'])} (`{c['id']}`) | {', '.join(c['criteria'])} "
                     f"| {c['pages_affected']} | {c['templates_affected'] if c['templates_affected'] is not None else ''} |")
    return lines


def markdown(before, after):
    doc = build(before, after)
    changed = [(x["id"], x["name"], x["before"], x["after"]) for x in doc["criteria"]["status_changes"]]
    pages = [(x["id"], x["name"], x["before"], x["after"]) for x in doc["criteria"]["pages_affected"]]
    rc = doc["root_causes"]
    sb, sa = before["score"], after["score"]
    cb, ca = before["coverage"], after["coverage"]
    lines = [f"# Accessibility comparison: {after['site']}", "",
             f"Before: {before['run_date']} ({before.get('baseline', '')})  ",
             f"After: {after['run_date']} ({after.get('baseline', '')})", "",
             "| | Before | After |", "|---|---:|---:|",
             f"| Verdict | {sb['verdict']} | {sa['verdict']} |",
             f"| Not compliant | {sb['failing']} | {sa['failing']} |",
             f"| Proven (compliant + not applicable) | {sb['proven']} | {sa['proven']} |",
             f"| Needs manual check | {sb['to_check']} | {sa['to_check']} |",
             f"| Root causes | {len(before.get('root_causes', []))} | {len(after.get('root_causes', []))} |",
             "", "Coverage (a difference here means the method changed, not only the site):", "",
             "| | Before | After |", "|---|---:|---:|",
             f"| Pages crawled | {cb['pages_crawled']} | {ca['pages_crawled']} |",
             f"| axe ran on | {cb['axe_ran_on']} | {ca['axe_ran_on']} |",
             f"| Templates sampled | {cb['templates_sampled']} | {ca['templates_sampled']} |",
             f"| Browsers | {', '.join(cb['browsers'])} | {', '.join(ca['browsers'])} |", ""]
    lines += ["## Root causes", "",
              f"{len(rc['fixed'])} fixed, {len(rc['new'])} new ({len(rc['new_high'])} Critical or High), "
              f"{len(rc['still_open'])} still open, {len(rc['changed_reach'])} with changed reach"
              + (f", {len(rc['set_aside_in_after'])} set aside in the after run" if rc["set_aside_in_after"] else "")
              + ". Matched by id or alias; the full lists are in comparison.json.", ""]
    for title, key in (("Fixed (in the before run only)", "fixed"), ("New (in the after run only)", "new")):
        if rc[key]:
            lines += [f"### {title}", "", *_table(rc[key]), ""]
    if rc["changed_reach"]:
        lines += ["### Changed reach", "", "| Cause | Severity | Pages | Templates |", "|---|---|---:|---:|"]
        for c in rc["changed_reach"]:
            b, a = c["before"], c["after"]
            lines.append(f"| {_cell(c['title'])} (`{c['id']}`) | " + " | ".join(
                str(a[k]) if a[k] == b[k] else f"{b[k]} → {a[k]}" for k in REACH) + " |")
        lines.append("")
    if changed:
        lines += ["## Status changes", "", "| Criterion | Before | After |", "|---|---|---|"]
        lines += [f"| {c} {n} | {LABEL.get(x, 'Not assessed')} | {LABEL[y]} |" for c, n, x, y in changed]
    else:
        lines.append("No criterion changed status.")
    if pages:
        lines += ["", "## Pages affected by failures", "", "| Criterion | Before | After |", "|---|---:|---:|"]
        lines += [f"| {c} {n} | {x} | {y} |" for c, n, x, y in pages]
    new = [c for c, _, x, y in changed if y == "not_compliant"]
    if new:
        lines += ["", f"New failures: {', '.join(new)}."]
    return "\n".join(lines) + "\n"


def load(path):
    p = Path(path).expanduser()
    return json.loads((p / "report.json" if p.is_dir() else p).read_text()), (p if p.is_dir() else p.parent)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("before", help="the earlier run folder or its report.json")
    ap.add_argument("after", help="the later run folder or its report.json")
    ap.add_argument("--out", help="folder for comparison.md and comparison.json (default: the after run's folder)")
    ap.add_argument("--fail-on", choices=("new-high",), help="exit 1 when a new Critical or High root cause appears")
    a = ap.parse_args(argv)
    before, _ = load(a.before)
    after, after_dir = load(a.after)
    out = Path(a.out).expanduser() if a.out else after_dir
    out.mkdir(parents=True, exist_ok=True)
    md = markdown(before, after)
    (out / "comparison.md").write_text(md)
    doc = build(before, after)
    (out / "comparison.json").write_text(json.dumps(doc, indent=1))
    print(md)
    high = doc["root_causes"]["new_high"]
    if a.fail_on == "new-high" and high:
        print(f"compare: {len(high)} new Critical or High root cause(s): {', '.join(high)}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
