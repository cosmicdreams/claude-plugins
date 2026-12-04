#!/usr/bin/env python3
"""Reduce Screaming Frog axe results, Playwright checks, recorded findings and manual reviews
to one verdict per WCAG 2.1 A/AA success criterion. Writes report.json, report.html and
manual-worksheet.md.

Usage:
  assess.py --frog <export dir> --pages <pages.json> --checks <checks dir> --out <dir>
            --site <name> [--findings findings.json] [--manual manual.json]
            [--proposals judgment/proposals.json] [--precision judgment/precision.json]
            [--crawl-list urls.txt] [--baseline "<what was tested>"] [--meta run-meta.json]

Statuses:
  not_compliant       a confirmed failure: an axe violation of a WCAG-tagged rule, a Playwright
                      failure the reviewer has not dismissed, an open recorded finding, or a
                      manual fail
  compliant           evidence that decides the whole criterion: the standard itself, a site-wide
                      axe pass for 3.1.1, a decisive Playwright check that passed on every sampled
                      template in all three browsers, or a recorded manual pass
  not_applicable      the full-crawl inventory proves the content type is absent, or a manual review
  proposed            the review step proposed a verdict from the evidence; a person must confirm it
  needs_manual_check  everything else, with whatever automated evidence exists shown as leads
"""
import argparse
import hashlib
import html
import json
import math
import re
import sys
from collections import defaultdict
from datetime import date
from pathlib import Path
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parent))
import criteria as C  # noqa: E402
import frog_inputs  # noqa: E402

BROWSERS = {"chromium", "firefox", "webkit"}
STATUSES = ("not_compliant", "proposed", "needs_manual_check", "compliant", "not_applicable")
VERDICTS = ("fail", "pass", "not_applicable", "undecided")
CONFIDENCE = ("high", "medium", "low")
CLOSED = {"done", "closed", "resolved", "fixed", "archived"}
# Words a ticket summary must contain to match a browser-check or contrast root cause.
CHECK_WORDS = {
    "keyboard-button-space": ("space", "enter", "keyboard", "toggle"),
    "keyboard-widget-activation": ("space", "enter", "keyboard", "arrow", "toggle"),
    "focus-pixel-difference": ("focus",),
    "tab-focus-preserves-context": ("focus",), "direct-focus-preserves-context": ("focus",),
    "tab-stop-order": ("focus",), "first-stop-skip-link": ("skip", "bypass"),
    "expanded-state-matches-target": ("expanded", "collapsed", "accordion"),
    "control-name-role-state": ("name", "label", "role", "state", "semantic"),
    "form-control-label": ("label",), "input-change-preserves-context": ("filter", "select", "change"),
    "native-tab-traversal": ("trap", "escape", "stuck", "tab"), "tab-traversal-exit": ("trap", "escape", "stuck", "tab"),
    "narrow-reflow": ("320", "scroll", "reflow"), "pixel-contrast": ("contrast",),
}


PLURAL = {"criterion": "criteria"}


def n(k, word):
    if k == 1:
        return f"{k} {word}"
    head, _, last = word.rpartition(" ")
    plural = PLURAL.get(last) or (last + "es" if last.endswith(("s", "sh", "ch", "x")) else last + "s")
    return f"{k} {head + ' ' if head else ''}{plural}"


def worst(sevs):
    s = [x for x in sevs if x in C.SEVERITY_ORDER]
    return min(s, key=C.SEVERITY_ORDER.index) if s else None


def load_json(path, default):
    return json.loads(Path(path).read_text()) if path and Path(path).is_file() else default


def path_of(url):
    parts = urlsplit(url)
    return (parts.path or "/") + (f"?{parts.query}" if parts.query else "")


def short_id(*parts):
    return hashlib.sha1("|".join(map(str, parts)).encode()).hexdigest()[:8]


def mapped(issue):
    """Criteria an axe issue bears on: the Guidelines column first, else the rule map.
    Criteria the standard decides (4.1.1) are never failed by a scanner."""
    scs = [s for s in frog_inputs.criteria_in(issue["guidelines"]) if s in C.IDS] or C.AXE_RULE_SC.get(issue["rule"], [])
    return [s for s in scs if s not in C.STANDARD_PASS]


def is_open(finding):
    return str(finding.get("status", "")).lower() not in CLOSED


def decides(finding):
    return finding.get("decides", True) is not False


def is_dismissed(row, dismissed):
    return any(d.get("criterion") == row.get("criterion") and d.get("check") in (None, row.get("check"))
               and d.get("page") in (None, row.get("page")) and d.get("browser") in (None, row.get("browser"))
               for d in dismissed)


def valid_proposal(p):
    return (p.get("criterion") in C.IDS and p.get("proposed") in VERDICTS and p.get("confidence") in CONFIDENCE
            and isinstance(p.get("rationale"), str) and p["rationale"].strip())


def reduce(frog, pages_doc, checks, findings, manual, contrast=None, proposals=None, folders=None, precision=None):
    pages = frog["pages"]
    npages = len(pages)
    reps = pages_doc.get("pages", [])
    rep_paths = {r["path"] for r in reps}
    ev = defaultdict(lambda: {"fail": [], "pages": set(), "templates": set(), "sev": [], "leads": [],
                              "findings": [], "known": [], "method": set()})
    unmapped = set()
    proposals = {p["criterion"]: p for p in (proposals or []) if valid_proposal(p)}

    # 1. Screaming Frog axe violations, every crawled page.
    by_rule = defaultdict(lambda: {"pages": set(), "n": 0, "impact": None, "issue": "", "sc": set(), "bp": None})
    for v in frog["violations"]:
        scs = mapped(v)
        r = by_rule[v["rule"] or v["issue"]]
        r["pages"].add(v["url"]); r["n"] += 1; r["impact"] = r["impact"] or v["impact"]; r["issue"] = v["issue"]
        r["sc"].update(scs)
        if not scs:
            r["bp"] = C.BEST_PRACTICE_LEADS.get(v["rule"])
            # Only an unmapped rule tagged WCAG 2.0/2.1 A or AA matters; best-practice, 2.2-only
            # and AAA rules are out of scope for a 2.1 AA verdict.
            if not r["bp"] and re.search(r"WCAG 2\.[01] AA?\b", v["guidelines"]):
                unmapped.add(v["rule"] or v["issue"])
    for rid, r in by_rule.items():
        if r["sc"]:
            for sc in r["sc"]:
                e = ev[sc]
                e["fail"].append(f"{r['issue'].rstrip('.')} (axe {rid}: {n(r['n'], 'instance')} on {n(len(r['pages']), 'page')})")
                e["pages"] |= r["pages"]; e["sev"].append(C.AXE_SEVERITY.get(r["impact"])); e["method"].add("Screaming Frog axe")
        elif r["bp"]:
            ev[r["bp"]]["leads"].append(f"Best-practice rule {rid} flagged {n(len(r['pages']), 'page')}: {r['issue']}")

    # 2. axe "incomplete": the scanner could not decide; a lead, never a failure.
    inc = defaultdict(lambda: {"pages": set(), "issue": "", "sc": set()})
    for v in frog["incomplete"]:
        scs = mapped(v)
        r = inc[v["rule"] or v["issue"]]; r["pages"].add(v["url"]); r["issue"] = v["issue"]; r["sc"].update(scs)
    for rid, r in inc.items():
        for sc in r["sc"]:
            ev[sc]["leads"].append(f"axe could not decide {rid} on {n(len(r['pages']), 'page')} (needs review)")

    # 3. Playwright checks on representative pages and scripted states, minus reviewer dismissals.
    dismissed = manual.get("dismissals", [])
    kept = [row for row in checks if not (row.get("result") == "fail" and is_dismissed(row, dismissed))]
    cres = defaultdict(lambda: {"pass": set(), "fail": defaultdict(lambda: {"pages": set(), "browsers": set(), "evidence": ""}),
                                "inconclusive": 0, "dismissed": 0, "seen": set()})
    for row in checks:
        for sc in re.findall(r"\d\.\d\.\d+", str(row.get("criterion", ""))):
            if sc not in C.IDS or sc in C.STANDARD_PASS:
                continue
            c = cres[sc]
            c["seen"].add((row.get("page"), row.get("browser")))
            res = row.get("result")
            if res == "fail" and is_dismissed(row, dismissed):
                c["dismissed"] += 1
                continue
            if res == "fail":
                f = c["fail"][row.get("check", "")]
                f["pages"].add(row.get("page")); f["browsers"].add(row.get("browser"))
                f["evidence"] = f["evidence"] or str(row.get("evidence", ""))[:240]
            elif res == "inconclusive":
                c["inconclusive"] += 1
            elif res == "pass":
                c["pass"].add((row.get("page"), row.get("browser")))
    browsers_run = {r.get("browser") for r in checks if r.get("browser")}
    for sc, c in cres.items():
        e = ev[sc]
        for check, f in c["fail"].items():
            e["fail"].append(f"Browser check {check} failed on {n(len(f['pages']), 'page')} "
                             f"[{', '.join(sorted(f['browsers']))}]")
            e["templates"] |= f["pages"]; e["sev"].append("High"); e["method"].add("Playwright")
        if c["inconclusive"]:
            e["leads"].append(f"{n(c['inconclusive'], 'browser check')} inconclusive")
        if c["dismissed"]:
            e["leads"].append(f"{n(c['dismissed'], 'browser-check failure')} dismissed by a reviewer as false positives")
        if not c["fail"] and c["pass"]:
            e["leads"].append(f"Browser checks passed on {n(len({p for p, _ in c['pass']}), 'template')} in "
                              f"{', '.join(sorted({b for _, b in c['pass']}))}")

    # 3b. Pixel contrast: text below threshold fails 1.4.3; border and outline readings are leads.
    samples = [s for g in (contrast or {}).get("groups", []) for s in g.get("samples", [])]
    text_fail = [s for s in samples if s.get("criterion") == "1.4.3" and s.get("result") == "fail"]
    if text_fail:
        e = ev["1.4.3"]
        low = min((s["ratio"] for s in text_fail if s.get("ratio") is not None), default=None)
        e["fail"].append(f"Pixel contrast: {n(len(text_fail), 'text sample')} below threshold on "
                         f"{n(len({s.get('page') for s in text_fail}), 'page')}"
                         + (f", lowest {low:.2f}:1" if low is not None else ""))
        e["templates"] |= {s.get("page") for s in text_fail}; e["sev"].append("High"); e["method"].add("Pixel contrast")
    for kind, label in (("control-border", "control-border"), ("focus-outline", "focus-outline")):
        rows = [s for s in samples if s.get("criterion") == "1.4.11" and s.get("kind") == kind]
        if failing := [s for s in rows if s.get("result") == "fail"]:
            ev["1.4.11"]["leads"].append(f"{n(len(failing), label + ' reading')} below 3:1 on "
                                         f"{n(len({s.get('page') for s in failing}), 'page')} (review whether each boundary is needed)")
    if inconclusive := [s for s in samples if s.get("criterion") == "1.4.3" and s.get("result") == "inconclusive"]:
        ev["1.4.3"]["leads"].append(f"{n(len(inconclusive), 'text sample')} over images or unstable pixels could not be measured")

    # 4. Recorded findings that are still open. Findings marked "decides": false (Jira as an
    # answer key) are matched and shown but never decide a criterion.
    for fnd in findings:
        if not is_open(fnd):
            continue
        for sc in fnd.get("criteria", []):
            if sc in C.IDS and sc not in C.STANDARD_PASS:
                if decides(fnd):
                    ev[sc]["findings"].append(fnd); ev[sc]["sev"].append(fnd.get("severity")); ev[sc]["method"].add("Recorded finding")
                else:
                    ev[sc]["known"].append(fnd)

    # 5. Manual reviews, newest per criterion. {"confirms": "<criterion>"} adopts the proposal.
    reviews = {}
    for rv in sorted(manual.get("reviews", []), key=lambda r: r.get("date", "")):
        cid = rv.get("criterion") or rv.get("confirms")
        if cid not in C.IDS:
            continue
        if rv.get("confirms") and not rv.get("verdict"):
            prop = proposals.get(cid)
            if not prop or prop["proposed"] == "undecided":
                continue
            rv = {**rv, "criterion": cid, "verdict": prop["proposed"],
                  "note": rv.get("note") or f"confirmed the proposed verdict: {prop['rationale']}"}
        reviews[cid] = rv

    # 6. Inventory for not-applicable decisions.
    def absent(cols):
        if not frog["inventory_available"]:
            return False
        for p in pages.values():
            for col in cols:
                v = p["inventory"].get(col)
                if v is None or math.isnan(v) or v != 0:
                    return False
        return True

    axe_everywhere = len(frog["axe_ran"]) == npages
    rows, conflicts = [], []
    for cid, name, lvl, anchor in C.CRITERIA:
        e = ev[cid]
        g = cid.rsplit(".", 1)[0]
        shown = e["findings"] + e["known"]
        r = {"id": cid, "name": name, "level": lvl, "principle": C.PRINCIPLES[cid[0]],
             "guideline": f"{g} {C.GUIDELINES[g]}", "url": f"https://www.w3.org/TR/WCAG21/#{anchor}",
             "leads": e["leads"], "findings": [{k: f.get(k) for k in ("key", "summary", "url")} for f in shown]}
        rv = reviews.get(cid)
        prop = proposals.get(cid)
        manual_fail = rv and rv.get("verdict") == "fail"
        if e["fail"] or e["findings"] or manual_fail:
            parts = list(e["fail"]) + [f"{f.get('key', 'Finding')}: {f.get('summary', '')}" for f in e["findings"]]
            sev = list(e["sev"])
            method = set(e["method"])
            if manual_fail:
                parts.append(f"Manual review by {rv.get('reviewer', 'a reviewer')} on {rv.get('date', '?')}: {rv.get('note', 'fails')}")
                sev.append(rv.get("severity", "High")); method.add("Manual review")
            elif rv and rv.get("verdict") in ("pass", "not_applicable"):
                conflicts.append(f"{cid}: manual {rv['verdict']} on {rv.get('date', '?')} conflicts with automated failures")
            r.update(status="not_compliant", severity=worst(sev) or "Medium", method=" + ".join(sorted(method)),
                     evidence="; ".join(parts), pages_affected=len({p for p in e["pages"] if p in pages}) or None,
                     templates_affected=len(e["templates"]) or None)
        elif cid in C.STANDARD_PASS:
            r.update(status="compliant", method="Standard", evidence=C.STANDARD_PASS[cid])
        elif rv and rv.get("verdict") == "pass":
            r.update(status="compliant", method="Manual review",
                     evidence=f"Passed manual review by {rv.get('reviewer', '?')} on {rv.get('date', '?')}"
                              + (f" ({rv['scope']})" if rv.get("scope") else "") + (f": {rv['note']}" if rv.get("note") else ""))
        elif rv and rv.get("verdict") == "not_applicable":
            r.update(status="not_applicable", method="Manual review",
                     evidence=f"Not applicable per {rv.get('reviewer', '?')} on {rv.get('date', '?')}: {rv.get('note', '')}")
        elif cid in C.AXE_SITEWIDE_PASS and axe_everywhere:
            r.update(status="compliant", method="Screaming Frog axe",
                     evidence=f"axe rules {', '.join(C.AXE_SITEWIDE_PASS[cid])} pass on all {npages} crawled pages")
        elif cid in C.DECISIVE_CHECKS and decisive(cres.get(cid), rep_paths, browsers_run):
            r.update(status="compliant", method="Playwright (3 browsers)",
                     evidence=f"{C.DECISIVE_CHECKS[cid]} on all {n(len(rep_paths), 'sampled page')} "
                              f"in Chromium, Firefox and WebKit")
        elif cid in C.NOT_APPLICABLE_WHEN_ABSENT and absent(C.NOT_APPLICABLE_WHEN_ABSENT[cid]):
            what = " or ".join(dict.fromkeys(C.ABSENT_PHRASE[c] for c in C.NOT_APPLICABLE_WHEN_ABSENT[cid]))
            r.update(status="not_applicable", method="Screaming Frog inventory",
                     evidence=f"No {what} on any of the {npages} crawled pages")
        elif prop and prop["proposed"] != "undecided":
            r.update(status="proposed", method="Review proposal", evidence=prop["rationale"],
                     proposal={k: prop.get(k) for k in ("proposed", "confidence", "rationale", "evidence", "pages",
                                                        "element", "jira", "confirm_steps", "severity")},
                     manual_steps="; ".join(prop.get("confirm_steps") or []) or C.STEPS[cid])
        else:
            if prop:
                e["leads"].append(f"Review could not decide: {prop['rationale']}")
            r.update(status="needs_manual_check", method="Not decided",
                     evidence="; ".join(e["leads"]) or "Automated checks cannot decide this criterion",
                     manual_steps=C.STEPS[cid])
        rows.append(r)

    counts = {s: sum(r["status"] == s for r in rows) for s in STATUSES}
    proven = counts["compliant"] + counts["not_applicable"]
    if counts["not_compliant"]:
        verdict = "Does not conform"
    elif counts["needs_manual_check"] or counts["proposed"]:
        verdict = "Conformance not established"
    else:
        verdict = "Conforms"
    score = {
        "verdict": verdict,
        "proven": proven,
        "failing": counts["not_compliant"],
        "proposed": counts["proposed"],
        "to_check": counts["needs_manual_check"],
        "to_check_with_automated_evidence": sum(1 for r in rows if r["status"] == "needs_manual_check" and r["leads"]),
    }
    report = {
        "standard": "WCAG 2.1 Level AA",
        "summary": counts,
        "score": score,
        "coverage": {
            "pages_crawled": npages,
            "axe_ran_on": len(frog["axe_ran"]),
            "inventory_available": frog["inventory_available"],
            "templates_sampled": len({rep["template"] for rep in reps}),
            "representative_pages": len(reps),
            "pages_covered_by_sampled_templates": pages_doc.get("pages_covered_by_sampled_templates"),
            "templates_not_sampled": pages_doc.get("templates_not_sampled", []),
            "browsers": sorted(browsers_run),
        },
        "unmapped_axe_rules": sorted(unmapped),
        "manual_conflicts": conflicts,
        "representatives": reps,
        "criteria": rows,
    }
    causes = root_causes(frog, kept, contrast, list(proposals.values()), folders or {})
    match_findings(causes, findings, frog, len({rep["template"] for rep in reps}))
    report["root_causes"] = causes
    report["validation"] = validate(report, findings, list(proposals.values()), precision)
    return report


def decisive(c, rep_paths, browsers_run):
    if not c or c["fail"] or c["inconclusive"] or not rep_paths or not BROWSERS <= browsers_run:
        return False
    needed = {(p, b) for p in rep_paths for b in BROWSERS}
    return needed <= c["pass"] and needed <= c["seen"]


# ------------------------------------------------------------------ root causes
def root_causes(frog, check_rows, contrast, proposals, folders):
    """Everything to fix, one entry per cause: axe rule and target, browser check and element,
    contrast selector and colour, or a high-confidence review finding."""
    import issues  # issues imports this module; import late
    from templates import template_key
    causes = []
    axe = issues.report(frog)
    guidelines = {v["rule"] or v["issue"]: v["guidelines"] for v in frog["violations"]}
    best = {}
    for v in axe["violations"]:
        paths = sorted({path_of(u) for u in v["urls"]})
        if v["criteria"]:
            causes.append({
                "id": f"axe-{v['rule']}-{short_id(v['rule'], v['target'])}", "source": "axe", "rule": v["rule"],
                "title": v["issue"], "target": v["target"], "sample": v["sample_snippet"][:200],
                "consequence": C.CONSEQUENCE_AXE.get(v["rule"], v["issue"]),
                "severity": C.AXE_SEVERITY.get(v["impact"], "Medium"), "provisional": False,
                "criteria": v["criteria"], "pages": paths, "templates": v["templates"],
                "pages_affected": len(paths), "templates_affected": len(v["templates"]),
                "instances": v["instances"], "third_party": v["third_party"], "evidence": [],
            })
        elif v["rule"] in C.BEST_PRACTICE_LEADS or "best practice" in guidelines.get(v["rule"], "").lower():
            b = best.setdefault(v["rule"], {"issue": v["issue"], "pages": set(), "templates": set(), "instances": 0,
                                            "targets": 0, "third_party": False})
            b["pages"] |= set(paths); b["templates"] |= set(v["templates"]); b["instances"] += v["instances"]
            b["targets"] += 1; b["third_party"] |= v["third_party"]
    for rule, b in best.items():
        lead = C.BEST_PRACTICE_LEADS.get(rule)
        causes.append({
            "id": f"bp-{rule}", "source": "axe", "rule": rule, "title": b["issue"], "target": n(b["targets"], "distinct target"),
            "consequence": C.CONSEQUENCE_AXE.get(rule, b["issue"]), "severity": "Low", "provisional": False,
            "best_practice": True, "criteria": [lead] if lead else [], "pages": sorted(b["pages"]),
            "templates": sorted(b["templates"]), "pages_affected": len(b["pages"]), "templates_affected": len(b["templates"]),
            "instances": b["instances"], "third_party": b["third_party"], "evidence": [],
        })
    for g in issues.group_checks(check_rows, folders):
        causes.append({
            "id": f"check-{g['check']}-{short_id(g['check'], g['subject'], *g['templates'])}", "source": "browser",
            "rule": g["check"], "title": g["subject"], "examples": g.get("examples", []),
            "consequence": C.CONSEQUENCE_CHECK.get(g["check"], g["check"]), "severity": "High", "provisional": True,
            "criteria": g["criteria"], "pages": g["pages"], "templates": g["templates"],
            "pages_affected": g["pages_affected"], "templates_affected": g["templates_affected"],
            "instances": g["instances"], "browsers": g["browsers"], "states": g["states"], "third_party": False,
            "evidence": g["evidence_folders"], "sample": g["sample_evidence"],
        })
    for g in issues.group_contrast(contrast):
        ratio = f"lowest {g['min_ratio']}:1 against {g['threshold']}:1" if g["min_ratio"] is not None else ""
        causes.append({
            "id": f"contrast-{short_id(g['selector'], g['foreground'])}", "source": "contrast", "rule": "pixel-contrast",
            "title": f"{', '.join(repr(t) for t in g['texts'][:2])} ({g['selector']})",
            "consequence": f"{C.CONSEQUENCE_CHECK['pixel-contrast']}: {ratio}", "severity": "High", "provisional": True,
            "criteria": [g["criterion"]], "pages": g["pages"], "templates": g["templates"],
            "pages_affected": g["pages_affected"], "templates_affected": g["templates_affected"],
            "instances": g["instances"], "browsers": g["browsers"], "states": g["states"], "third_party": False,
            "evidence": g["crops"],
        })
    for p in proposals:
        if p["proposed"] == "fail" and p["confidence"] == "high" and p.get("pages") and p.get("element"):
            causes.append({
                "id": f"review-{p['criterion']}", "source": "review", "rule": p["criterion"], "title": p["element"],
                "consequence": p["rationale"], "severity": p.get("severity") or "High", "provisional": True,
                "label": "Found by review, awaiting confirmation", "criteria": [p["criterion"]],
                "pages": p["pages"], "templates": [], "pages_affected": len(p["pages"]), "templates_affected": None,
                "instances": len(p["pages"]), "third_party": False, "evidence": p.get("evidence") or [],
                "cited_jira": p.get("jira") or [],
            })
    for c in causes:
        if c["templates_affected"] is None:
            tmpl = {template_key(frog["pages"][u]) for u in frog["pages"] if path_of(u) in set(c["pages"])}
            c["templates"], c["templates_affected"] = sorted(tmpl), len(tmpl) or None
    order = {s: i for i, s in enumerate(C.SEVERITY_ORDER)}
    return sorted(causes, key=lambda c: (order.get(c["severity"], 9), -(c["templates_affected"] or 0),
                                         -c["pages_affected"], c["id"]))


GENERIC = {"unnamed", "moves", "focus", "elements", "element", "input", "button", "with", "from", "that", "this",
           "more", "learn", "link", "links", "stops", "forward", "backward", "node", "page", "path", "depth",
           "controls", "expanded", "true", "false", "image", "template"}


def cause_words(cause):
    text = " ".join([cause["title"], *cause.get("examples", [])]).lower()
    return set(re.findall(r"[a-z]{4,}", text)) - GENERIC


def match_findings(causes, findings, frog, sampled_templates):
    """Attach open recorded findings (Jira keys) to the root causes they describe."""
    from templates import template_key
    template_of = {path_of(u): template_key(p) for u, p in frog["pages"].items()}
    for c in causes:
        c["jira"] = []
        rpaths, rtemplates = set(c["pages"]), set(c["templates"])
        for f in findings:
            if not is_open(f) or not f.get("key"):
                continue
            fpaths = {p for p in f.get("pages") or [] if isinstance(p, str)}
            ftemplates = {template_of[p] for p in fpaths if p in template_of}
            text = f"{f.get('summary', '')} {f.get('component', '')}".lower()
            shared = bool(re.search(r"\[global|header|footer", text)) and (c["templates_affected"] or 0) * 2 >= sampled_templates
            same_page = bool(fpaths & rpaths)
            if c["source"] == "review":
                hit = f["key"] in c.get("cited_jira", [])
            elif c["source"] == "axe":
                # The rule is specific, so a ticket on another page of the same template counts.
                hit = c["rule"] in (f.get("axe_rules") or []) and (same_page or bool(ftemplates & rtemplates)
                                                                  or not fpaths or shared)
            else:
                # Browser checks and contrast are generic, so they need the same page, or a shared
                # header or footer component seen on at least half the sampled templates.
                # On the same page, the ticket must also name something the cause names.
                words = CHECK_WORDS.get(c["rule"], ())
                hit = (bool(set(f.get("criteria") or []) & set(c["criteria"])) and any(w in text for w in words)
                       and (shared or same_page and bool(cause_words(c) & set(re.findall(r"[a-z]{4,}", text)))))
            if hit:
                c["jira"].append(f["key"])
        c["new"] = not c["jira"]


# ------------------------------------------------------------------ validation
def validate(report, findings, proposals, precision):
    """Compare automated and proposed results with recorded findings used as an answer key."""
    key = [f for f in findings if f.get("source") == "jira" and is_open(f)]
    if not key:
        return None
    causes = report["root_causes"]
    status = {r["id"]: r["status"] for r in report["criteria"]}
    issues_out = []
    for f in key:
        found = [c["id"] for c in causes if f["key"] in c["jira"]]
        found += [f"proposal-{p['criterion']}" for p in proposals
                  if p["proposed"] == "fail" and f["key"] in (p.get("jira") or [])]
        issues_out.append({"key": f["key"], "summary": f.get("summary", ""), "criteria": f.get("criteria", []),
                           "detectability": f.get("detectability", ""), "found": bool(found), "found_by": found,
                           "criterion_status": {sc: status.get(sc) for sc in f.get("criteria", [])}})
    per = {}
    for cid in C.IDS:
        known = [i for i in issues_out if cid in i["criteria"]]
        new = [c for c in causes if c["new"] and cid in c["criteria"] and c["severity"] != "Low"]
        if known or new:
            per[cid] = {"known": len(known), "found": sum(i["found"] for i in known),
                        "missed": sum(not i["found"] for i in known), "new": len(new),
                        "status": status.get(cid)}
    scoped = [i for i in issues_out if i["criteria"]]
    sample = [s for s in (precision or []) if s.get("verdict") in ("true_positive", "false_positive", "uncertain")]
    tp = sum(s["verdict"] == "true_positive" for s in sample)
    fp = sum(s["verdict"] == "false_positive" for s in sample)
    new = [c for c in causes if c["new"] and c["severity"] != "Low"]
    return {
        "answer_key": "open, relevant Jira issues",
        "issues": issues_out,
        "known": len(issues_out),
        "found": sum(i["found"] for i in issues_out),
        "recall": round(sum(i["found"] for i in issues_out) / len(issues_out), 3),
        "known_with_criteria": len(scoped),
        "recall_with_criteria": round(sum(i["found"] for i in scoped) / len(scoped), 3) if scoped else None,
        "per_criterion": per,
        "precision_sample": {"size": len(sample), "true_positive": tp, "false_positive": fp,
                             "uncertain": sum(s["verdict"] == "uncertain" for s in sample),
                             "precision": round(tp / (tp + fp), 3) if tp + fp else None, "items": sample},
        "new_findings": [{k: c.get(k) for k in ("id", "source", "title", "consequence", "severity", "criteria",
                                                  "pages_affected", "templates_affected", "evidence", "pages")}
                         for c in new],
    }


# ------------------------------------------------------------------ worksheet
def worksheet(report):
    lines = [f"# Manual checks: {report['site']}", "",
             f"{report['score']['to_check']} criteria need a person and {report['score']['proposed']} carry a proposed "
             "verdict to confirm. Record each result in `manual.json` and run `judge.py apply`; the report merges it.", "",
             "```json", json.dumps({"reviews": [{"confirms": "2.4.2", "reviewer": "Name", "date": "YYYY-MM-DD",
                                                 "note": "what you checked"},
                                                {"criterion": "1.4.13", "verdict": "pass | fail | not_applicable",
                                                 "reviewer": "Name", "date": "YYYY-MM-DD", "scope": "all templates",
                                                 "note": "what you checked"}],
                                    "dismissals": [{"criterion": "2.4.7", "check": "<check id>", "page": "/path",
                                                    "browser": "firefox", "reason": "why it is a false positive",
                                                    "reviewer": "Name", "date": "YYYY-MM-DD"}]}, indent=2), "```", "",
             "## Pages to use", ""]
    for r in report["representatives"]:
        lines.append(f"- {r['template']} ({n(r['count'], 'page')}): {r['url']}")
    for r in report["criteria"]:
        if r["status"] not in ("needs_manual_check", "proposed"):
            continue
        lines += ["", f"## {r['id']} {r['name']} (Level {r['level']})", "", f"[Understanding]({r['url']})", ""]
        if r["status"] == "proposed":
            pr = r["proposal"]
            lines += [f"Proposed: **{LABEL_VERDICT[pr['proposed']]}** ({pr['confidence']} confidence). {pr['rationale']}", ""]
        lines += [f"- [ ] {s.strip()}" for s in r["manual_steps"].split(";") if s.strip()]
        if r["leads"]:
            lines += ["", "Automated leads:"] + [f"- {x}" for x in r["leads"]]
    return "\n".join(lines) + "\n"


# ------------------------------------------------------------------ render
STATUS = {"not_compliant": ("fail", "Not compliant"), "proposed": ("proposed", "Proposed"),
          "needs_manual_check": ("check", "Needs manual check"), "compliant": ("pass", "Compliant"),
          "not_applicable": ("na", "Not applicable")}
LABEL_VERDICT = {"fail": "fail", "pass": "pass", "not_applicable": "not applicable", "undecided": "undecided"}
SOURCE = {"axe": "axe-core in Screaming Frog", "browser": "browser check", "contrast": "pixel contrast",
          "review": "review of the evidence"}
METER = {"Critical": 4, "High": 3, "Medium": 2, "Low": 1}
JIRA = "https://velir.atlassian.net/browse/"
E = html.escape


def _fmt_date(value):
    d = date.fromisoformat(value)
    return f"{d.day} {d.strftime('%B %Y')}"


def _browsers(names):
    return ", ".join({"webkit": "WebKit"}.get(b, b.capitalize()) for b in names)


def _steps(text):
    return [s.strip() for s in (text or "").split(";") if s.strip()]


def render(report, template):
    T = template
    rows, counts, score, cov = report["criteria"], report["summary"], report["score"], report["coverage"]
    npages = cov["pages_crawled"]
    causes = report.get("root_causes", [])
    val = report.get("validation")
    m = report.get("meta", {})

    def mark(st):
        return f'<span class="mark mark--{STATUS[st][0]}" aria-hidden="true"></span>'

    def meter(sev):
        return '<span class="meter" aria-hidden="true">' + "".join(
            f'<i class="{"on" if i < METER[sev] else ""}"></i>' for i in range(4)) + "</span>"

    def anchor(cid):
        return f'#c-{cid.replace(".", "-")}'

    def links(paths, limit=3):
        return ", ".join(f'<a href="{E(x)}">{E(Path(x).name or x)}</a>' for x in paths[:limit])

    def boxes(steps, label):
        items = "".join(f'<li><span class="box" aria-hidden="true"></span>{E(s)}</li>' for s in steps)
        return f'<ul class="steps" aria-label="{E(label)}">{items}</ul>'

    DASH = '<span class="muted" aria-hidden="true">–</span><span class="sr">None</span>'
    run_human = _fmt_date(report["run_date"])
    site = E(report["site"])
    local = "ddev" in (report.get("baseline") or "").lower()
    title = f"Local copy of {site}" if local else site
    commit = m.get("commit")
    scope = f"Commit {E(commit)}, tested {run_human}" if commit else f"Tested {run_human}"

    head = T[:T.index('<div class="progress"')]
    head = re.sub(r"<title>.*?</title>", lambda _: f"<title>Accessibility assessment: {title}, {run_human}</title>", head, flags=re.S)
    head = re.sub(r'(<p class="page-header__meta">)Run [^<]*(</p>)', lambda g: f"{g[1]}Run {run_human}{g[2]}", head)
    head = re.sub(r'(<h1 class="page-header__site">)[^<]*(</h1>)', lambda g: f"{g[1]}{title}{g[2]}", head)
    head = head.replace('<p class="page-header__std">WCAG 2.1 Level AA</p>',
                        f'<p class="page-header__std">WCAG 2.1 Level AA</p>\n      <p class="page-header__scope">{scope}</p>')
    tail = T[T.index("  </main>"):]
    tail = re.sub(r"(<span>)[^<]*· WCAG 2\.1 Level AA · Run [^<]*(</span>)",
                  lambda g: f"{g[1]}{title} · WCAG 2.1 Level AA · Run {run_human}{g[2]}", tail)

    met = counts["compliant"] + counts["not_applicable"]
    out = [head, f"""<div class="progress" role="region" aria-label="Progress toward conformance">
    <p class="progress__verdict">{E(score["verdict"])}</p>
    <div class="progress__bar" aria-hidden="true">
      <span class="seg seg--fail" style="flex-grow:{counts["not_compliant"]}"></span><span class="seg seg--proposed" style="flex-grow:{counts["proposed"]}"></span><span class="seg seg--check" style="flex-grow:{counts["needs_manual_check"]}"></span><span class="seg seg--pass" style="flex-grow:{met}"></span>
    </div>
    <p class="progress__counts"><strong>{met} of 50 met</strong> · {counts["not_compliant"]} failing · {counts["proposed"]} proposed · {counts["needs_manual_check"]} to check</p>
  </div>

  <main id="main" class="page-body">
"""]

    # Coverage comes first.
    docs, crashes, disc = cov.get("documents_not_assessed"), cov.get("crashes"), cov.get("pages_discovered")
    reps = report["representatives"]
    bits = [f"<strong>{npages}</strong> of {disc if disc is not None else npages} discovered pages scanned with axe-core",
            f"<strong>{cov['templates_sampled']}</strong> templates tested in {_browsers(cov['browsers']) or 'no browser'} "
            f"through {n(len(reps), 'page')}" + (f" and {n(cov['states'], 'scripted state')}" if cov.get("states") else ""),
            n(crashes, "browser crash") if crashes is not None else "browser crashes not recorded"]
    if docs is not None:
        bits.append(f"<strong>{docs}</strong> documents (PDF and other files) not assessed")
    out.append(f"""    <div class="coverage-banner coverage-banner--info" role="note">
      <span><strong>Coverage:</strong> {"; ".join(bits)}.</span>
    </div>

""")
    vh = {"Conforms": "Conforms to WCAG 2.1 Level AA",
          "Does not conform": "Does not conform to WCAG 2.1 Level AA",
          "Conformance not established": "Conformance to WCAG 2.1 Level AA not yet established"}[score["verdict"]]
    out.append(f"""    <section class="verdict" aria-labelledby="verdict-h">
      <h2 id="verdict-h" class="verdict__h">{vh}</h2>
      <ul class="verdict__counts">
        <li>{mark("not_compliant")}<strong>{counts["not_compliant"]}</strong> not compliant</li>
        <li>{mark("proposed")}<strong>{counts["proposed"]}</strong> proposed, awaiting confirmation</li>
        <li>{mark("needs_manual_check")}<strong>{counts["needs_manual_check"]}</strong> need a manual check</li>
        <li>{mark("compliant")}<strong>{counts["compliant"]}</strong> compliant</li>
        <li>{mark("not_applicable")}<strong>{counts["not_applicable"]}</strong> not applicable</li>
      </ul>
      <p class="verdict__rule">To conform, all 50 criteria must be compliant or not applicable. A proposed verdict comes from a review of the captured evidence and counts only after a person confirms it.</p>
    </section>
""")

    out.append('    <section aria-labelledby="board-h">\n      <h2 class="section" id="board-h">All 50 criteria at a glance</h2>\n      <div class="board">\n')
    words = (("not_compliant", "failing"), ("proposed", "proposed"), ("needs_manual_check", "to check"),
             ("compliant", "compliant"), ("not_applicable", "not applicable"))
    for pk, pname in C.PRINCIPLES.items():
        pr = [r for r in rows if r["id"][0] == pk]
        parts = [f"{k} {w}" for st, w in words if (k := sum(r["status"] == st for r in pr))]
        cells = []
        for g in dict.fromkeys(r["guideline"] for r in pr):
            lis = []
            for r in [x for x in pr if x["guideline"] == g]:
                label = STATUS[r["status"]][1].lower()
                if r["status"] == "proposed":
                    label = f'proposed {LABEL_VERDICT[r["proposal"]["proposed"]]}, awaiting confirmation'
                al = f'{r["id"]} {r["name"]}: {label}' + (f', {r["severity"].lower()} severity' if r.get("severity") else "")
                lis.append(f'<li><a class="cell" href="{anchor(r["id"])}" aria-label="{E(al)}">{mark(r["status"])}'
                           f'<span class="cell__id">{r["id"]}</span></a></li>')
            cells.append(f'<ul class="board__gl" aria-label="Guideline {E(g)}">{"".join(lis)}</ul>')
        out.append(f'      <div class="board__row">\n        <h3 class="board__p">{pname}<span class="board__n">{len(pr)} criteria: {", ".join(parts)}</span></h3>\n'
                   f'        <div class="board__cells">{"".join(cells)}</div>\n      </div>\n')
    out.append("      </div>\n    </section>\n\n")

    # Developers: one entry per root cause.
    sevkey = re.search(r'<dl class="sevkey">.*?</dl>', T, re.S)
    fixable = [c for c in causes if not c.get("third_party")]
    third = [c for c in causes if c.get("third_party")]
    out.append(f"""    <section aria-labelledby="dev-h">
      <h2 class="section" id="dev-h">For developers: fix</h2>
      <p class="lede">{n(len(fixable), "root cause")}. Each is one defect, however many pages repeat it. {sum(c["new"] for c in fixable)} have no Jira issue yet and carry a <span class="tag tag--new">New</span> badge.</p>
      {sevkey[0] if sevkey else ""}
""")
    if not fixable:
        out.append("      <p>No root causes found.</p>\n")
    for sev in C.SEVERITY_ORDER:
        grp = [c for c in fixable if c["severity"] == sev]
        if not grp:
            continue
        out.append(f'      <h3 class="sevhead">{meter(sev)}{sev} <span class="sevhead__n">{n(len(grp), "root cause")}</span></h3>\n      <ol class="items">')
        for c in grp:
            key = ("".join(f'<a class="jira" href="{E(JIRA + k)}">{E(k)}</a>' for k in c["jira"])
                   if c["jira"] else '<span class="tag tag--new">New</span>')
            crit = ", ".join(f'<a href="{anchor(x)}">{x}</a>' for x in c["criteria"]) or "best practice"
            reach = [n(c["pages_affected"], "page")] + ([n(c["templates_affected"], "template")] if c.get("templates_affected") else [])
            how = SOURCE[c["source"]] + (f" in {_browsers(c['browsers'])}" if c.get("browsers") else "")
            if c.get("states"):
                how += f" (states: {', '.join(c['states'])})"
            example = f' <span class="muted">For example {E(c["pages"][0])}</span>' if c["pages"] else ""
            flag = f'<p class="flag">{E(c["label"])}</p>' if c.get("label") else ""
            prov = ", provisional" if c.get("provisional") else ""
            evid = f" Evidence: {links(c['evidence'])}." if c.get("evidence") else ""
            what = c["title"] if c["source"] != "review" else f"Element: {c['title']}"
            out.append(f"""
        <li class="item">
          <p class="item__key">{key}<span class="item__crit">{crit}</span></p>
          <div class="item__body">
            {flag}<h4>{E(c["consequence"].rstrip("."))}.</h4>
            <p>{E(what)}.{example}</p>
            <p class="muted">Affects {" and ".join(reach)}. Found by {E(how)}. {sev} severity{prov}.{evid}</p>
          </div>
        </li>""")
        out.append("</ol>\n")
    if third:
        out.append(f'      <p class="muted">{n(len(third), "further root cause")} sit inside third-party widgets; report.json lists them.</p>\n')
    out.append("    </section>\n\n")

    # Reviewers: proposals to confirm, then what nobody has decided.
    proposed = [x for x in rows if x["status"] == "proposed"]
    todo = [x for x in rows if x["status"] == "needs_manual_check"]
    out.append(f"""    <section aria-labelledby="rev-h">
      <h2 class="section" id="rev-h">For reviewers: check by hand</h2>
      <p class="lede">Confirm or override {n(len(proposed), "proposed verdict")}, then decide the {n(len(todo), "criterion")} with no verdict. Record results in manual.json; <code>{{"confirms": "2.4.2", "reviewer": "Name", "date": "YYYY-MM-DD"}}</code> accepts a proposal.</p>
""")
    if proposed:
        out.append('      <h3 class="subhead">Proposed verdicts</h3>\n      <ol class="items items--check">')
        for r in proposed:
            pr = r["proposal"]
            evid = f" Evidence: {links(pr.get('evidence') or [], 4)}." if pr.get("evidence") else ""
            out.append(f"""
        <li class="item">
          <p class="item__key"><a href="{anchor(r["id"])}">{r["id"]}</a><span>Level {r["level"]}</span></p>
          <div class="item__body">
            <h4 class="item__h">{E(r["name"])}</h4>
            <p><strong>Proposed {LABEL_VERDICT[pr["proposed"]]}</strong>, {pr["confidence"]} confidence. {E(pr["rationale"])}{evid}</p>
            {boxes(_steps(r["manual_steps"]), f"Steps to confirm {r['id']}")}
          </div>
        </li>""")
        out.append("\n      </ol>\n")
    if todo:
        out.append('      <h3 class="subhead">No verdict yet</h3>\n      <ol class="items items--check">')
        for r in todo:
            lead = f'<p class="muted">{E("; ".join(r["leads"]))}.</p>' if r["leads"] else ""
            out.append(f"""
        <li class="item">
          <p class="item__key"><a href="{anchor(r["id"])}">{r["id"]}</a><span>Level {r["level"]}</span></p>
          <div class="item__body">
            <h4 class="item__h">{E(r["name"])}</h4>
            {lead}{boxes(_steps(r["manual_steps"]), f"Steps for {r['id']}")}
          </div>
        </li>""")
        out.append("\n      </ol>\n")
    out.append("    </section>\n\n")

    thead = re.search(r'    <section aria-labelledby="detail-h">.*?</thead>\n', T, re.S)[0]
    out.append(thead.replace(">Tickets<", ">Jira<"))
    for pk, pname in C.PRINCIPLES.items():
        pid = pname.lower()
        out.append(f'          <tbody id="tb-{pid}"><tr class="tr-p"><th colspan="9" scope="colgroup" id="tp-{pid}"><button type="button" class="ptoggle" aria-expanded="true" aria-controls="tb-{pid}"><span class="ptoggle__chev" aria-hidden="true"></span>{pname}</button></th></tr>')
        lastg = None
        for r in [x for x in rows if x["id"][0] == pk]:
            if r["guideline"] != lastg:
                out.append(f'<tr class="tr-g"><th colspan="9" scope="colgroup">Guideline {E(r["guideline"])}</th></tr>')
                lastg = r["guideline"]
            cls, label = STATUS[r["status"]]
            if r["status"] == "proposed":
                label = f'Proposed: {LABEL_VERDICT[r["proposal"]["proposed"]]}'
            pages = f'{r["pages_affected"]} of {npages}' if r.get("pages_affected") else DASH
            sev = f'{meter(r["severity"])}{r["severity"]}' if r.get("severity") else DASH
            uniq = {f.get("key"): f for f in r["findings"] if f.get("key")}
            tks = ('<span class="tks">' + "".join(
                f'<a href="{E(f["url"])}">{E(k)}</a>' if f.get("url") else E(k) for k, f in uniq.items())
                + "</span>") if uniq else DASH
            out.append(f"""<tr id="c-{r["id"].replace(".", "-")}" class="tr-c tr-{cls}">
          <th scope="row" class="num">{r["id"]}</th>
          <td><a href="{r["url"]}">{E(r["name"])}</a></td>
          <td>{r["level"]}</td>
          <td class="st"><span class="st__in">{mark(r["status"])}<span>{label}</span></span></td>
          <td>{E(r["method"])}</td>
          <td>{E(r["evidence"])}</td>
          <td class="num">{pages}</td>
          <td class="sev">{sev}</td>
          <td>{tks}</td>
        </tr>""")
        out.append("</tbody>\n")
    out.append("        </table>\n      </div>\n    </section>\n\n")

    not_sampled = cov["templates_not_sampled"]
    states = f", plus {n(cov['states'], 'scripted state')} such as opened and applied filters" if cov.get("states") else ""
    skipped = f" {n(len(not_sampled), 'smaller template')} were not tested in the browser." if not_sampled else ""
    out.append(f"""    <section aria-labelledby="method-h">
      <h2 class="section" id="method-h">Method and scope</h2>
      <dl class="facts">
        <div><dt>Site tested</dt><dd>{E(report.get("baseline") or "")}. No public host was contacted.</dd></div>
        <div><dt>Crawl</dt><dd>Screaming Frog SEO Spider {E(str(m.get("sf_version", "?")))} rendered {npages} HTML pages with JavaScript and ran axe-core on {cov["axe_ran_on"]}. External links were not crawled.</dd></div>
        <div><dt>Browser checks</dt><dd>Playwright keyboard, focus, zoom, reflow, text-spacing, hover, orientation, shortcut and pixel-contrast checks, with screenshots and crops, in {E(_browsers(cov["browsers"]) or "no browser")}. They ran on {n(len(reps), "page")} from {n(cov["templates_sampled"], "template")}: one typical page per template, and for templates of more than 50 pages also the page with the most words{states}.{skipped} {n(crashes or 0, "browser crash")} recorded. No screen reader was run; the accessibility tree stands in for one.</dd></div>
        <div><dt>Review step</dt><dd>Each criterion the evidence could not decide went to a review packet: the criterion's intent, a decision rule, the screenshots and crops, the leads and the known Jira issues. The reviewer proposed a verdict, a confidence and the steps to confirm it. A proposal never makes a criterion compliant; a person confirms or overrides it.</dd></div>
        <div><dt>Not applicable</dt><dd>{"Decided from a full-crawl inventory of media, forms and inputs, or by a recorded review." if cov["inventory_available"] else "No inventory columns in the crawl, so nothing was marked not applicable automatically."}</dd></div>
        <div><dt>Severity</dt><dd>Velir scale from axe-core impact: critical is Critical, serious is High, moderate and minor are Medium, best practice is Low. Browser-check, contrast and review findings have no axe impact; they are rated High until a person confirms them.</dd></div>
        <div><dt>Out of scope</dt><dd>WCAG 2.2 and AAA results{f" ({n(cov['out_of_scope_rules'], 'axe rule')})" if cov.get("out_of_scope_rules") else ""}, and the documents in the coverage line.</dd></div>
        <div><dt>Pages tested in the browser</dt><dd><ul class="pages">{"".join(f"<li>{E(r['template'])}: {E(r['path'])} ({r['count']})</li>" for r in reps)}</ul></dd></div>
      </dl>
""")
    if val:
        ps = val["precision_sample"]
        if ps["precision"] is not None:
            prec = (f"A reviewer checked a sample of {n(ps['size'], 'reported root cause')}: "
                    f"{ps['true_positive']} of {ps['true_positive'] + ps['false_positive']} were real defects "
                    f"({round(100 * ps['precision'])}% precision)" + (f" and {ps['uncertain']} were uncertain" if ps["uncertain"] else "") + ".")
        else:
            prec = "No precision sample was recorded."
        scoped = (f" Counting only the {val['known_with_criteria']} that name a criterion, it found "
                  f"{sum(i['found'] for i in val['issues'] if i['criteria'])}." if val["known_with_criteria"] != val["known"] else "")
        table = "".join(
            f'<tr class="tr-c"><th scope="row" class="num"><a href="{anchor(cid)}">{cid}</a></th><td class="num">{v["known"]}</td>'
            f'<td class="num">{v["found"]}</td><td class="num">{v["missed"]}</td><td class="num">{v["new"]}</td>'
            f'<td class="st"><span class="st__in">{mark(v["status"])}<span>{STATUS[v["status"]][1]}</span></span></td></tr>'
            for cid, v in val["per_criterion"].items())
        missed = ", ".join(i["key"] for i in val["issues"] if not i["found"]) or "none"
        out.append(f"""      <h3 class="subhead" id="validation-h">Checked against known issues</h3>
      <p>The {val["known"]} open accessibility issues in Jira served as an answer key and decided no criterion. This run found {val["found"]} of them ({round(100 * val["recall"])}% recall).{scoped} {prec} It also found {n(len(val["new_findings"]), "root cause")} of Medium severity or higher that no open Jira issue describes; they carry the New badge above.</p>
      <div class="tablewrap" role="region" aria-label="Known issues by criterion, scrollable" tabindex="0">
        <table class="criteria vt">
          <caption>Known issues found and missed, and new root causes, by criterion</caption>
          <thead><tr><th scope="col" class="num">ID</th><th scope="col" class="num">Known</th><th scope="col" class="num">Found</th><th scope="col" class="num">Missed</th><th scope="col" class="num">New</th><th scope="col">Status here</th></tr></thead>
          <tbody>{table}</tbody>
        </table>
      </div>
      <p class="muted">Missed: {E(missed)}.</p>
""")
    out.append("    </section>\n\n")
    out.append(tail)
    return "".join(out)


def _relative(paths, base, out):
    import os
    return [os.path.relpath(Path(base) / x, out) for x in paths]


def coverage_extras(frog, meta, checks_meta):
    """Coverage facts that live outside the reducer: discovery, documents, states, crashes."""
    pages = checks_meta.get("pages", []) or []
    states = sum(len(p.get("states") or []) for p in pages) + sum(
        len(p.get("states") or []) for p in checks_meta.get("extraStates", []) or [])
    crashes = checks_meta.get("crashes")
    out_of_scope = {v["rule"] or v["issue"] for v in frog["violations"]
                    if not mapped(v) and v["rule"] not in C.BEST_PRACTICE_LEADS
                    and "best practice" not in (v["guidelines"] or "").lower()
                    and not re.search(r"WCAG 2\.[01] AA?\b", v["guidelines"] or "")}
    return {"pages_discovered": meta.get("discovered_pages"), "documents_not_assessed": meta.get("documents"),
            "states": states, "crashes": None if crashes is None else sum(c.get("result") != "retry" for c in crashes),
            "crash_retries": None if crashes is None else sum(c.get("result") == "retry" for c in crashes),
            "out_of_scope_rules": len(out_of_scope)}


def main(argv=None, *, frog=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--frog", required=True)
    ap.add_argument("--pages", required=True)
    ap.add_argument("--checks", required=True, help="folder holding checks.json, contrast.json and run-meta.json")
    ap.add_argument("--out", required=True)
    ap.add_argument("--site", required=True)
    ap.add_argument("--findings")
    ap.add_argument("--manual")
    ap.add_argument("--proposals", help="judgment/proposals.json written by the review step")
    ap.add_argument("--precision", help="judgment/precision.json: sampled root causes classified by a reviewer")
    ap.add_argument("--crawl-list", help="limit the crawl exports to these URLs, as the runner did")
    ap.add_argument("--baseline", default="")
    ap.add_argument("--meta", help="JSON with sf_version, crawl_db_id, commit, ...")
    ap.add_argument("--run-date", default=date.today().isoformat())
    ap.add_argument("--template", default=str(Path(__file__).resolve().parent.parent / "template" / "accessibility-report.html"))
    a = ap.parse_args(argv)

    if frog is None:
        try:
            listed = ([u.strip() for u in Path(a.crawl_list).read_text().splitlines() if u.strip()]
                      if a.crawl_list else None)
            frog = frog_inputs.load(a.frog, page_urls=listed)
        except frog_inputs.ExportError as e:
            sys.exit(f"assess: {e}")
    checks_dir = Path(a.checks)
    if not (checks_dir / "checks.json").is_file():
        sys.exit(f"assess: no checks.json in {checks_dir}; run the browser checks first")
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    checks_meta = load_json(checks_dir / "run-meta.json", {})
    folders = {(c.get("page"), c.get("state"), c.get("browser")): _relative([c["folder"]], checks_dir, out)[0]
               for c in checks_meta.get("coverage", []) if c.get("folder")}
    contrast = load_json(checks_dir / "contrast.json", {})
    for g in contrast.get("groups", []):
        for smp in g.get("samples", []):
            smp["crops"] = _relative(smp.get("crops") or [], checks_dir, out)
    report = reduce(frog, load_json(a.pages, {}), load_json(checks_dir / "checks.json", []),
                    load_json(a.findings, []), load_json(a.manual, {}), contrast=contrast,
                    proposals=load_json(a.proposals, []), folders=folders, precision=load_json(a.precision, []))
    meta = load_json(a.meta, {})
    report["coverage"].update(coverage_extras(frog, meta, checks_meta))
    report.update(site=a.site, run_date=a.run_date, baseline=a.baseline, meta={**meta, "checks": {
        k: checks_meta.get(k) for k in ("playwright", "browsers", "startedAt", "endedAt", "crashes")}})
    (out / "report.json").write_text(json.dumps(report, indent=1))
    (out / "report.html").write_text(render(report, Path(a.template).read_text()))
    (out / "manual-worksheet.md").write_text(worksheet(report))
    s, c = report["score"], report["summary"]
    print(f"{s['verdict']}: {c['not_compliant']} not compliant, {c['compliant']} compliant, {c['not_applicable']} not applicable, "
          f"{c['proposed']} proposed, {c['needs_manual_check']} still manual; {len(report['root_causes'])} root causes "
          f"-> {out / 'report.html'}")
    if v := report.get("validation"):
        p = v["precision_sample"]["precision"]
        print(f"validation: found {v['found']} of {v['known']} known issues (recall {v['recall']:.0%}); "
              f"precision {'n/a' if p is None else f'{p:.0%}'} on {v['precision_sample']['size']} sampled; "
              f"{len(v['new_findings'])} new root causes of Medium or higher")
    for c in report["manual_conflicts"]:
        print(f"conflict: {c}", file=sys.stderr)
    if report["unmapped_axe_rules"]:
        print(f"note: axe rules with no criterion mapping: {', '.join(report['unmapped_axe_rules'])}", file=sys.stderr)


if __name__ == "__main__":
    main()
