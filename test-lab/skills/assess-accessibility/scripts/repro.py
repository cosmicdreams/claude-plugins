#!/usr/bin/env python3
"""Reproduce failing browser-check causes on a fresh, settled page before they are reported.

    python3 repro.py <checks folder> [--benchmark <benchmark folder>]

For every browser-check root cause that fails (not leads) and every High pixel-contrast cause, the
check that found it runs again on one page-state in each browser where it failed: a fresh browser
context, the page loaded and settled (network quiet, no finite animation running), the pointer
parked. `checks/repro.mjs` runs the same detector functions as the checks, skipping every other
check; this module picks the targets and decides, from the rows that come back, whether the cause's
element failed again. Up to two attempts per browser; the second runs only where the first did not
reproduce. Writes <checks>/repro/<cause id>/repro.json and the index <checks>/repro/repro.json.

A cause is reproduced when any browser failed it again, not reproduced when every browser read the
element and passed it on every attempt, and inconclusive otherwise. `demote` turns the failing rows
of a cause that did not reproduce into inconclusive rows, so the report lists it as a lead.
"""
import argparse
import json
import re
import subprocess
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import criteria as C  # noqa: E402

ATTEMPTS = 2
# Site searches can reach an external index from the server: reproduction never loads a search page
# or a URL with a search query, and repro.mjs blocks any such request it would send.
SEARCH_PATH = re.compile(r"/search(?:/|$|[-_?])", re.I)
SEARCH_PARAM = re.compile(r"^(?:keywords?|search|search_api_fulltext|q|query|keys|term|s)$", re.I)


def is_search(page, state=None):
    from urllib.parse import parse_qsl, urlsplit
    parts = urlsplit(page or "")
    if SEARCH_PATH.search(parts.path) or any(SEARCH_PARAM.match(k) for k, _ in parse_qsl(parts.query)):
        return True
    return bool(state) and bool(SEARCH_PATH.search(json.dumps(state)) or re.search(r"keyword|search", json.dumps(state), re.I))


def _evidence(row):
    try:
        ev = json.loads(row.get("evidence") or "{}")
    except (TypeError, ValueError):
        return {}
    return ev if isinstance(ev, dict) else {}


def element_key(row):
    """(direction, element) a row is about: the element checked, never where focus went. The
    element is None for a page-level reading (a traversal that ended without a trap)."""
    import issues
    ev = _evidence(row)
    if isinstance(ev.get("targets"), list):
        ids = sorted({issues.NUMBER.sub("", str(t.get("id", ""))) for t in ev["targets"]})
        element = "controls #" + ", #".join(ids)
    elif "expected" in ev:
        element = issues._describe(ev["expected"])
    elif "trap" in ev:
        element = issues._describe(ev["trap"]) if ev["trap"] else None
    elif isinstance(ev.get("element"), dict):
        element = issues._describe(ev["element"])
    elif "element" in ev:
        element = issues.subject(row)
    elif "tag" in ev or "text" in ev:
        element = issues._describe(ev)
    else:
        element = None
    return ev.get("direction"), issues.fingerprint(element) if element else None


def contrast_key(selector, foreground):
    import issues
    return " ".join(issues.IDS.sub("", issues.INDICES.sub("", selector or "")).split()) or "(no selector)", \
        tuple(foreground or ())


def _cause_id(prefix, *parts):
    import assess
    return f"{prefix}-{assess.short_id(*parts)}"


def members_of(cause, row):
    """Whether a failing check row belongs to this cause, as issues.group_checks grouped it."""
    import issues
    return (row.get("result") == "fail" and row.get("check") == cause["check"]
            and issues.subject(row) in cause["members"]
            and (not cause["merged"] or (row.get("template") or row.get("page")) in cause["templates"]))


def causes(check_rows, contrast):
    """The causes to reproduce: browser checks that fail, and High contrast text, with their rows."""
    import issues
    out = []
    rows = [r for r in check_rows if r.get("check") not in C.LEAD_CHECKS]
    for g in issues.group_checks(rows):
        cause = {"id": f"check-{g['check']}-{__import__('assess').short_id(g['check'], g['fingerprint'])}",
                 "source": "browser", "check": g["check"], "title": g["subject"], "criteria": g["criteria"],
                 "members": g["members"], "templates": g["templates"], "merged": "examples" in g,
                 "pages": g["pages"], "browsers": g["browsers"]}
        cause["rows"] = [r for r in rows if members_of(cause, r)]
        out.append(cause)
    for g in issues.group_contrast(contrast):
        if C.contrast_severity(g["min_ratio"]) != "High":
            continue
        key = (g["selector"], tuple(g["foreground"]))
        samples = [{**s, "selector": grp.get("selector"), "foreground": grp.get("foreground")}
                   for grp in (contrast or {}).get("groups", []) if grp.get("criterion") == "1.4.3"
                   and grp.get("kind", "text") == "text" and contrast_key(grp.get("selector"), grp.get("foreground")) == key
                   for s in grp.get("samples", []) if s.get("result") == "fail"]
        out.append({"id": _cause_id("contrast", g["selector"], g["foreground"]), "source": "contrast",
                    "check": "pixel-contrast", "title": f"{', '.join(repr(t) for t in g['texts'][:2])} ({g['selector']})",
                    "criteria": [g["criterion"]], "selector": g["selector"], "foreground": g["foreground"],
                    "pages": g["pages"], "browsers": g["browsers"], "rows": samples})
    return out


def _states(meta):
    found = {}
    for entry in (meta.get("pages") or []) + (meta.get("extraStates") or []):
        for state in entry.get("states") or []:
            found[(entry["path"], state["name"])] = state
    return found


def plan(cause_list, meta):
    """One target per cause and failing browser: the page-state where it failed that most causes
    share, so one page load serves several causes."""
    states = _states(meta)
    shared = Counter((r.get("page"), r.get("state")) for c in cause_list for r in c["rows"])
    targets = []
    for c in cause_list:
        for browser in sorted({r.get("browser") for r in c["rows"]}):
            mine = [r for r in c["rows"] if r.get("browser") == browser
                    and not is_search(r.get("page"), states.get((r.get("page"), r.get("state"))) or r.get("state"))]
            if not mine:
                continue  # it failed only on search pages, which reproduction never loads
            page, state = min({(r.get("page"), r.get("state")) for r in mine},
                              key=lambda ps: (-shared[ps], ps[0] or "", ps[1] or ""))
            here = [r for r in mine if (r.get("page"), r.get("state")) == (page, state)]
            if c["source"] == "contrast":
                keys = sorted({contrast_key(r["selector"], r["foreground"]) for r in here})
                raw = sorted({r["selector"] for r in here})
            else:
                keys, raw = sorted({element_key(r) for r in here}, key=str), []
            if state is not None and (page, state) not in states:
                continue  # a state the run cannot replay; the cause stays as it was
            targets.append({"cause": c["id"], "browser": browser, "page": page, "state": state,
                            "state_steps": states.get((page, state)), "check": c["check"], "keys": keys, "raw": raw,
                            "first_pass": [_literal(r) for r in here[:3]]})
    return targets


def _literal(row):
    keep = {k: row.get(k) for k in ("check", "result", "page", "state", "browser", "ratio", "threshold", "text")
            if row.get(k) is not None}
    if "evidence" in row:
        keep["evidence"] = str(row["evidence"])[:400]
    return keep


def outcome(target, observed):
    """reproduced, not_reproduced or inconclusive for one target from one attempt's readings."""
    if observed is None or observed.get("error"):
        return "inconclusive", []
    if target["check"] == "pixel-contrast":
        keys = {tuple(k[:1]) + (tuple(k[1]),) for k in target["keys"]}
        hits = [r for r in observed.get("contrast", []) if contrast_key(r.get("selector"), r.get("foreground")) in keys]
    else:
        keys = {tuple(k) for k in target["keys"]}
        directions = {k[0] for k in keys}
        hits = []
        for r in observed.get("rows", []):
            if r.get("check") != target["check"]:
                continue
            key = element_key(r)
            if key in keys or (key[1] is None and key[0] in directions and r.get("result") != "fail"):
                hits.append(r)
    results = {r.get("result") for r in hits}
    verdict = "reproduced" if "fail" in results else "not_reproduced" if "pass" in results else "inconclusive"
    return verdict, [_literal(r) for r in hits[:5]]


def _items(targets):
    items = {}
    for t in targets:
        key = (t["page"], t["state"], t["browser"])
        item = items.setdefault(key, {"key": f"{len(items) + 1}-{t['browser']}", "page": t["page"],
                                      "state": t["state_steps"], "browser": t["browser"], "checks": [], "contrast": []})
        if t["check"] == "pixel-contrast":
            item["contrast"] = sorted(set(item["contrast"]) | set(t["raw"]))
        elif t["check"] not in item["checks"]:
            item["checks"].append(t["check"])
    return items


def run(checks_dir, benchmark=None, log=print):
    """Reproduce every eligible cause of a checks folder; returns the index written to repro/repro.json."""
    import assess
    checks_dir = Path(checks_dir).resolve()
    out = checks_dir / "repro"
    meta = assess.load_json(checks_dir / "run-meta.json", {})
    cause_list = causes(assess.load_json(checks_dir / "checks.json", []), assess.load_json(checks_dir / "contrast.json", {}))
    targets = plan(cause_list, meta)
    started = time.monotonic()
    history = defaultdict(list)
    pending = targets
    for attempt in range(1, ATTEMPTS + 1):
        if not pending:
            break
        folder = out / f"attempt-{attempt}"
        folder.mkdir(parents=True, exist_ok=True)
        items = _items(pending)
        (folder / "targets.json").write_text(json.dumps({"origin": meta["origin"].rstrip("/") + "/",
                                                         "items": list(items.values())}, indent=1))
        log(f"reproduction attempt {attempt}: {len(pending)} cause-browser targets on {len(items)} page loads")
        cmd = ["node", "repro.mjs", "--targets", str(folder / "targets.json"), "--out", str(folder)]
        if benchmark:
            cmd += ["--benchmark", str(Path(benchmark).resolve())]
        p = subprocess.run(cmd, cwd=HERE / "checks")
        if p.returncode != 0:
            raise RuntimeError(f"repro.mjs failed (exit {p.returncode}); see {folder}")
        observed = {o["key"]: o for o in assess.load_json(folder / "observed.json", [])}
        again = []
        for t in pending:
            item = items[(t["page"], t["state"], t["browser"])]
            o = observed.get(item["key"])
            verdict, seen = outcome(t, o)
            rel = lambda name: str((folder / o[name]).relative_to(checks_dir)) if o and (folder / o[name]).is_file() else None  # noqa: E731
            history[(t["cause"], t["browser"])].append({
                "attempt": attempt, "outcome": verdict, "observations": seen, "error": (o or {}).get("error"),
                "seconds": round((o or {}).get("ms", 0) / 1000, 1), "before": rel("before"), "after": rel("after")})
            if verdict != "reproduced":
                again.append(t)
        pending = again
    seconds = round(time.monotonic() - started, 1)
    index, skipped = [], []
    by_cause = defaultdict(list)
    for t in targets:
        by_cause[t["cause"]].append(t)
    for c in cause_list:
        per = {}
        for t in by_cause.get(c["id"], []):
            runs = history[(c["id"], t["browser"])]
            outcomes = [r["outcome"] for r in runs]
            per[t["browser"]] = {"page": t["page"], "state": t["state"], "first_pass": t["first_pass"],
                                 "attempts": runs,
                                 "reproduced": True if "reproduced" in outcomes else False
                                 if outcomes and all(o == "not_reproduced" for o in outcomes) else "inconclusive"}
        if not per:
            skipped.append({"id": c["id"], "title": c["title"], "pages": c["pages"],
                            "reason": "failed only on search pages (never loaded) or on states the run cannot replay"})
            continue
        values = [b["reproduced"] for b in per.values()]
        entry = {k: c[k] for k in ("id", "source", "check", "title", "criteria", "pages", "browsers")
                 if k in c}
        entry.update({k: c[k] for k in ("members", "templates", "merged", "selector", "foreground") if k in c})
        entry.update(reproduced=True if True in values else False if all(v is False for v in values) else "inconclusive",
                     by_browser=per, path=f"repro/{c['id']}/repro.json")
        (out / c["id"]).mkdir(parents=True, exist_ok=True)
        (out / c["id"] / "repro.json").write_text(json.dumps(entry, indent=1) + "\n")
        index.append(entry)
    doc = {"seconds": seconds, "attempts_max": ATTEMPTS, "targets": len(targets),
           "settle": "fresh context, load and network idle, no finite animation running (8 s cap), pointer parked",
           "causes": index, "skipped_search": skipped}
    (out / "repro.json").write_text(json.dumps(doc, indent=1) + "\n")
    counts = Counter(str(e["reproduced"]) for e in index)
    log(f"reproduction: {counts.get('True', 0)} reproduced, {counts.get('False', 0)} did not reproduce, "
        f"{counts.get('inconclusive', 0)} inconclusive, in {seconds} s")
    return doc


def demote(check_rows, contrast, doc):
    """Rows and contrast samples with the failures of causes that did not reproduce made
    inconclusive (marked "not_reproduced" with the cause id), and the list of those causes."""
    gone = [c for c in (doc or {}).get("causes", []) if c.get("reproduced") is False]
    if not gone:
        return check_rows, contrast, []
    rows = [dict(r) for r in check_rows]
    for c in gone:
        if c["source"] != "browser":
            continue
        for r in rows:
            if members_of(c, r):
                r.update(result="inconclusive", not_reproduced=c["id"])
    contrast = json.loads(json.dumps(contrast or {}))
    for c in gone:
        if c["source"] != "contrast":
            continue
        key = (c["selector"], tuple(c["foreground"]))
        for grp in contrast.get("groups", []):
            if grp.get("criterion") == "1.4.3" and contrast_key(grp.get("selector"), grp.get("foreground")) == key:
                for s in grp.get("samples", []):
                    if s.get("result") == "fail":
                        s.update(result="inconclusive", not_reproduced=c["id"])
    return rows, contrast, gone


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("checks", help="a checks folder holding checks.json, contrast.json and run-meta.json")
    ap.add_argument("--benchmark", help="serve this benchmark folder's pages, as run.mjs --benchmark did")
    a = ap.parse_args(argv)
    run(a.checks, a.benchmark)


if __name__ == "__main__":
    main()
