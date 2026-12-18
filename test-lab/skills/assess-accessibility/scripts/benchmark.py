#!/usr/bin/env python3
"""Score a benchmark run of the browser checks against the benchmark's answer key.

    python3 benchmark.py --answers <benchmark>/answers.json --run <out dir> [--out benchmark.json]

The run folder comes from `node checks/run.mjs --benchmark <benchmark> --out <dir>` and holds
checks.json and contrast.json. Each browser is scored apart: a planted defect is one unit per
browser. A defect is found (true positive) when a failing row on its page has its check and
criterion and evidence containing its `match` text; otherwise it is missed (false negative). A
failing row that matches no planted defect is a false positive, counted once per browser, page,
check, criterion and element. Inconclusive rows are not findings; a planted defect that only
drew inconclusive rows is counted as a lead beside the miss. A false positive on an element the
key lists as clean is named, so a known trap shows by name.

The motion checks run in one browser (the run's `motionEngine` in run-meta.json, Chromium unless it was not
asked for), because their result does not depend on the engine. In every other browser they are neither
expected nor counted, so a Chromium-only run is scored on the same planted defects as before.

A planted lead (`leads` in the key: a check whose answer is a lead for a person, not a failure, such as the
4.1.3 status-message checks) is found when an inconclusive row has its check, criterion and `match`; an
inconclusive row of such a check that matches no planted lead is a false positive.

Contrast samples are scored as the checks contrast-text (1.4.3), contrast-control-border and
contrast-focus-outline (1.4.11).

When the run folder holds repro/repro.json (`python3 repro.py <run> --benchmark <benchmark>`), the
run is scored again after reproduction: failures of causes that did not reproduce on a fresh,
settled page become inconclusive, as in the report. Both scores are printed and written.

`--write-precision <file>` writes each check's first-pass precision, with the date and the tool's
commit, for the confidence model (benchmark/precision.json).
"""
import argparse
import datetime as dt
import json
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from assess import load_json  # noqa: E402
import repro  # noqa: E402


def contrast_rows(contrast):
    """Contrast samples as check rows, with the sample (less its crop paths) as evidence."""
    rows = []
    for group in contrast.get("groups", []):
        for sample in group.get("samples", []):
            kind = sample.get("kind") or group.get("kind") or "text"
            evidence = {k: v for k, v in sample.items() if k not in ("crops", "browser", "page", "state")}
            rows.append({"criterion": sample.get("criterion", group.get("criterion")), "check": f"contrast-{kind}",
                         "page": sample.get("page"), "browser": sample.get("browser"), "state": sample.get("state"),
                         "result": sample.get("result"), "evidence": json.dumps(evidence)})
    return rows


def element_of(row):
    """A short name for the element a row is about, to tell false positives apart."""
    try:
        ev = json.loads(row.get("evidence") or "{}")
    except ValueError:
        return ""
    if not isinstance(ev, dict):
        return ""
    for key in ("element", "text", "selector", "id"):
        if isinstance(ev.get(key), str) and ev[key].strip():
            return " ".join(ev[key].split())[:70]
    for key in ("trap", "expected", "stuck"):
        if isinstance(ev.get(key), dict) and ev[key].get("text"):
            return " ".join(ev[key]["text"].split())[:70]
    return ""


MOTION_CHECKS = {"auto-moving-content", "flash-threshold", "self-navigation"}


def score(answers, checks, contrast, motion_engine=None):
    rows = checks + contrast_rows(contrast)
    lead_checks = {i["check"] for p in answers["pages"] for i in p.get("leads", [])}
    pages = {p["path"]: p for p in answers["pages"]}
    browsers = sorted({r["browser"] for r in rows if r.get("page") in pages and r.get("browser")})
    found, missed, false_pos = [], [], {}
    for browser in browsers:
        skip = MOTION_CHECKS if motion_engine and browser != motion_engine else set()
        mine = [r for r in rows if r.get("browser") == browser and r.get("page") in pages and r.get("check") not in skip]
        for path, page in pages.items():
            here = [r for r in mine if r["page"] == path]
            claimed = set()
            planted = [(i, "fail") for i in page.get("failing", []) if i["check"] not in skip]
            planted += [(i, "inconclusive") for i in page.get("leads", [])]
            for item, wanted in planted:
                same = [i for i, r in enumerate(here) if r["check"] == item["check"] and r["criterion"] == item["criterion"]
                        and item.get("match", "") in (r.get("evidence") or "")]
                hits = [i for i in same if here[i]["result"] == wanted]
                claimed.update(hits)
                unit = {"browser": browser, "page": path, "check": item["check"], "criterion": item["criterion"],
                        "element": item["element"]}
                if hits:
                    found.append(unit)
                else:
                    missed.append({**unit, "lead": wanted == "fail" and any(here[i]["result"] == "inconclusive" for i in same)})
            for i, r in enumerate(here):
                if i in claimed or r["result"] != ("inconclusive" if r["check"] in lead_checks else "fail"):
                    continue
                trap = next((c["element"] for c in page.get("clean", [])
                             if c.get("check", r["check"]) == r["check"] and c.get("match", "") in (r.get("evidence") or "")), None)
                element = trap or element_of(r)
                unit = false_pos.setdefault((browser, path, r["check"], r["criterion"], element), {
                    "browser": browser, "page": path, "check": r["check"], "criterion": r["criterion"],
                    "element": element, "clean_trap": bool(trap), "states": []})
                state = r.get("state") or "baseline"
                if state not in unit["states"]:
                    unit["states"].append(state)
    false_pos = list(false_pos.values())

    def table(field):
        keys = sorted({u[field] for u in found + missed + false_pos})
        out = {}
        for k in keys:
            tp = sum(u[field] == k for u in found)
            fp = sum(u[field] == k for u in false_pos)
            fn = sum(u[field] == k for u in missed)
            out[k] = metrics(tp, fp, fn, sum(u[field] == k and u["lead"] for u in missed))
        return out

    return {
        "browsers": browsers,
        "by_check": table("check"),
        "by_criterion": table("criterion"),
        "by_browser": table("browser"),
        "totals": metrics(len(found), len(false_pos), len(missed), sum(u["lead"] for u in missed)),
        "true_positives": found, "false_negatives": missed, "false_positives": false_pos,
    }


def metrics(tp, fp, fn, leads=0):
    return {"tp": tp, "fp": fp, "fn": fn, "leads": leads,
            "precision": round(tp / (tp + fp), 3) if tp + fp else None,
            "recall": round(tp / (tp + fn), 3) if tp + fn else None}


def render(result):
    fmt = lambda v: "-" if v is None else f"{v:.2f}"  # noqa: E731
    lines = []
    for title, field in (("check", "by_check"), ("criterion", "by_criterion"), ("browser", "by_browser")):
        width = max([len(title)] + [len(k) for k in result[field]]) + 2
        lines.append(f"{title:<{width}}{'TP':>4}{'FP':>4}{'FN':>4}{'lead':>6}{'prec':>7}{'recall':>8}")
        for k, m in result[field].items():
            lines.append(f"{k:<{width}}{m['tp']:>4}{m['fp']:>4}{m['fn']:>4}{m['leads']:>6}{fmt(m['precision']):>7}{fmt(m['recall']):>8}")
        lines.append("")
    t = result["totals"]
    lines.append(f"total: TP {t['tp']}  FP {t['fp']}  FN {t['fn']}  (leads {t['leads']})  "
                 f"precision {fmt(t['precision'])}  recall {fmt(t['recall'])}")
    traps = [u for u in result["false_positives"] if u["clean_trap"]]
    lines.append("clean traps flagged:" + ("" if traps else " none"))
    for u in traps:
        lines.append(f"  {u['browser']} {u['page']} {u['check']} ({', '.join(u['states'])}): {u['element']}")
    other = [u for u in result["false_positives"] if not u["clean_trap"]]
    if other:
        lines.append("other false positives:")
        for u in other:
            lines.append(f"  {u['browser']} {u['page']} {u['check']} {u['criterion']}: {u['element']}")
    return "\n".join(lines)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--answers", required=True)
    ap.add_argument("--run", required=True, help="folder holding checks.json and contrast.json")
    ap.add_argument("--out", help="where to write benchmark.json (default: in the run folder)")
    ap.add_argument("--write-precision", help="write per-check first-pass precision here (benchmark/precision.json)")
    a = ap.parse_args(argv)
    run = Path(a.run)
    if not (run / "checks.json").is_file():
        sys.exit(f"no checks.json in {run}")
    answers, engine = load_json(a.answers, None), load_json(run / "run-meta.json", {}).get("motionEngine")
    rows, contrast = load_json(run / "checks.json", []), load_json(run / "contrast.json", {})
    result = score(answers, rows, contrast, engine)
    print(render(result))
    doc = load_json(run / "repro" / "repro.json", None)
    if doc:
        rows, contrast, gone = repro.demote(rows, contrast, doc)
        after = score(answers, rows, contrast, engine)
        result["after_repro"] = {**after, "not_reproduced": [x["id"] for x in gone], "repro_seconds": doc.get("seconds")}
        print("\nafter reproduction on a fresh, settled page:")
        print(render(after))
        print(f"did not reproduce ({len(gone)}):" + "".join(f"\n  {x['id']} {x['title']} [{', '.join(x['browsers'])}]" for x in gone))
        print(f"true positives: {result['totals']['tp']} first pass, {after['totals']['tp']} after reproduction; "
              f"reproduction took {doc.get('seconds')} s")
    Path(a.out or run / "benchmark.json").write_text(json.dumps(result, indent=1) + "\n")
    if a.write_precision:
        commit = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=Path(__file__).resolve().parent,
                                capture_output=True, text=True).stdout.strip() or None
        Path(a.write_precision).write_text(json.dumps({
            "date": dt.date.today().isoformat(), "commit": commit,
            "note": "First-pass precision per check from the benchmark (before reproduction); confidence.py reads it",
            "checks": {k: {f: m[f] for f in ("precision", "tp", "fp")} for k, m in result["by_check"].items()},
        }, indent=1) + "\n")


if __name__ == "__main__":
    main()
