#!/usr/bin/env python3
"""Turn the expert guide's downloaded answers into manual.json and judgment/precision.json, then apply.

  guide_answers.py <answers.json> <run folder> [--no-apply]

Each answered criterion becomes a manual.json review: a confirmation when the answer agrees with the
tool's proposal, otherwise a review with its own verdict (and severity for a fail). "Can't tell" writes
nothing. False-positive ticks on a browser check become dismissals. Classified findings replace the
model's rows for those causes in judgment/precision.json, with classified_by set to the reviewer.
Existing entries are kept; an entry for the same criterion, reviewer and date is replaced, so running
it twice adds nothing. Then `judge.py apply` re-renders the report.
"""
import argparse
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import assess  # noqa: E402
import criteria as C  # noqa: E402
import guide  # noqa: E402

VERDICTS = {v for v, _ in guide.VERDICTS}
PRECISION = {v for v, _ in guide.PRECISION_VERDICTS}
DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def check(answers, report):
    """Problems with the answers file, each in words the person who ran the tool can act on."""
    if not isinstance(answers, dict) or answers.get("format") != guide.FORMAT:
        return [f"not a guide answers file (expected \"format\": \"{guide.FORMAT}\")"]
    bad = []
    if not str(answers.get("reviewer") or "").strip():
        bad.append("reviewer name is empty: fill in \"Your name\" at the top of the guide and download again")
    if not DATE.match(str(answers.get("date") or "")):
        bad.append(f"date {answers.get('date')!r} is not YYYY-MM-DD")
    if answers.get("site") and report.get("site") and answers["site"] != report["site"]:
        bad.append(f"answers are for {answers['site']}, this run is for {report['site']}")
    for cid, a in (answers.get("criteria") or {}).items():
        if cid not in C.IDS:
            bad.append(f"criterion {cid!r} is not a WCAG 2.1 A or AA criterion")
            continue
        if not isinstance(a, dict):
            bad.append(f"{cid}: answer must be an object")
            continue
        if a.get("verdict") not in VERDICTS | {None, ""}:
            bad.append(f"{cid}: verdict {a.get('verdict')!r} is not one of {', '.join(sorted(VERDICTS))}")
        if a.get("severity") not in (None, "") and a.get("severity") not in guide.SEVERITIES:
            bad.append(f"{cid}: severity {a.get('severity')!r} is not one of {', '.join(guide.SEVERITIES)}")
        if a.get("proposed") not in (None, "", "fail", "pass", "not_applicable"):
            bad.append(f"{cid}: proposed {a.get('proposed')!r} is not a verdict")
        for fp in a.get("false_positives") or []:
            if not isinstance(fp, dict) or not fp.get("check") or not fp.get("page"):
                bad.append(f"{cid}: a false-positive tick needs check and page")
    known = {i for c in report.get("root_causes", []) + report.get("suppressed_causes", [])
             for i in [c.get("id"), *(c.get("aliases") or [])] if i}
    known |= {d["id"] for d in (report.get("documents") or {}).get("sample") or []}
    for pid, a in (answers.get("precision") or {}).items():
        if pid not in known:
            bad.append(f"finding {pid!r} is not a root cause of this run")
        elif not isinstance(a, dict) or a.get("verdict") not in PRECISION | {None, ""}:
            bad.append(f"finding {pid}: verdict {a.get('verdict') if isinstance(a, dict) else a!r} is not one of "
                       f"{', '.join(sorted(PRECISION))}")
    return bad


def to_manual(answers):
    """(reviews, dismissals, skipped criteria) from the answers."""
    who, day = answers["reviewer"].strip(), answers["date"]
    reviews, dismissals, skipped = [], [], []
    for cid, a in sorted((answers.get("criteria") or {}).items()):
        v, note = a.get("verdict"), (a.get("note") or "").strip()
        for fp in a.get("false_positives") or []:
            dismissals.append({"criterion": cid, "check": fp["check"], "page": fp["page"],
                               "reason": note or "false positive found by the expert review", "reviewer": who, "date": day})
        if not v or v == "cant_tell":
            skipped.append(cid)
            continue
        base = {"reviewer": who, "date": day, "note": note or "checked with the expert guide"}
        if a.get("severity") and v == "fail":
            base["severity"] = a["severity"]
        if a.get("proposed") == v:
            reviews.append({"confirms": cid, **base})
        else:
            reviews.append({"criterion": cid, "verdict": v, "scope": "expert guide", **base})
    return reviews, dismissals, skipped


def _same(x, y, keys):
    return all(x.get(k) == y.get(k) for k in keys)


def merge(manual, reviews, dismissals):
    """manual.json with the new entries added; an earlier entry for the same thing by the same
    reviewer on the same day is replaced, and every other entry is kept."""
    out = {**manual}
    kept = [r for r in manual.get("reviews", []) or []
            if not any((r.get("criterion") or r.get("confirms")) == (n.get("criterion") or n.get("confirms"))
                       and _same(r, n, ("reviewer", "date")) for n in reviews)]
    out["reviews"] = kept + reviews
    dkeys = ("criterion", "check", "page", "browser", "reviewer", "date")
    out["dismissals"] = [d for d in manual.get("dismissals", []) or []
                         if not any(_same(d, n, dkeys) for n in dismissals)] + dismissals
    return out


def merge_precision(rows, answers, report):
    """precision.json with the reviewer's classifications in place of earlier rows for those causes."""
    who, day = answers["reviewer"].strip(), answers["date"]
    causes = {i: c for c in report.get("root_causes", []) + report.get("suppressed_causes", [])
              for i in [c.get("id"), *(c.get("aliases") or [])] if i}
    new = {}
    for pid, a in (answers.get("precision") or {}).items():
        if a.get("verdict") and pid in causes:
            c = causes[pid]
            new[pid] = {"id": pid, "source": c.get("source"), "verdict": a["verdict"],
                        "note": (a.get("note") or "").strip() or "classified with the expert guide",
                        "evidence": c.get("evidence") or [], "classified_by": who, "date": day}
    return [r for r in rows or [] if r.get("id") not in new] + list(new.values())


def manual_path(run):
    recorded = (assess.run_inputs(run).get("manual")
                if (run / "run.json").is_file() or (run / "assess-args.json").is_file() else None)
    return Path(recorded) if recorded else run / "inputs" / "manual.json"


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("answers")
    ap.add_argument("run")
    ap.add_argument("--no-apply", action="store_true", help="write manual.json and precision.json only")
    a = ap.parse_args(argv)
    run = Path(a.run).expanduser().resolve()
    report = assess.load_json(run / "report.json", None)
    if report is None:
        sys.exit(f"guide_answers: {run / 'report.json'} is missing")
    try:
        answers = json.loads(Path(a.answers).read_text())
    except (OSError, ValueError) as e:
        sys.exit(f"guide_answers: cannot read {a.answers}: {e}")
    if bad := check(answers, report):
        sys.exit("guide_answers: answers rejected, nothing was written:\n  " + "\n  ".join(bad))
    reviews, dismissals, skipped = to_manual(answers)
    mpath = manual_path(run)
    manual = merge(assess.load_json(mpath, {}), reviews, dismissals)
    mpath.parent.mkdir(parents=True, exist_ok=True)
    mpath.write_text(json.dumps(manual, indent=1) + "\n")
    ppath = run / "judgment" / "precision.json"
    classified = [p for p, x in (answers.get("precision") or {}).items() if x.get("verdict")]
    docs = {d["id"]: d for d in (report.get("documents") or {}).get("sample") or []}
    checked = [{"id": p, "check": docs[p]["check"], "failures": docs[p]["failures"], "verdict": x["verdict"],
                "note": (x.get("note") or "").strip(), "classified_by": answers["reviewer"].strip(), "date": answers["date"]}
               for p, x in (answers.get("precision") or {}).items() if p in docs and x.get("verdict")]
    if checked:
        dpath = run / "judgment" / "documents-review.json"
        dpath.parent.mkdir(exist_ok=True)
        kept = [x for x in assess.load_json(dpath, []) if x.get("id") not in {c["id"] for c in checked}]
        dpath.write_text(json.dumps(kept + checked, indent=1) + "\n")
    classified = [p for p in classified if p not in docs]
    if classified:
        ppath.parent.mkdir(exist_ok=True)
        ppath.write_text(json.dumps(merge_precision(assess.load_json(ppath, []), answers, report), indent=1) + "\n")
    confirms = sum("confirms" in r for r in reviews)
    print(f"guide_answers: {confirms} confirmed, {len(reviews) - confirms} reviewed with their own verdict, "
          f"{len(dismissals)} dismissed, {len(classified)} findings classified, {len(checked)} documents checked"
          + (f"; no verdict for {', '.join(skipped)}" if skipped else "") + f" -> {mpath}")
    if not a.no_apply:
        import judge
        judge.apply(run)


if __name__ == "__main__":
    main()
