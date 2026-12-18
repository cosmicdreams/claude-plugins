#!/usr/bin/env python3
"""Reduce Screaming Frog axe results, Playwright checks, recorded findings and manual reviews
to one verdict per WCAG 2.1 A/AA success criterion. Writes report.json, report.html,
manual-worksheet.md and expert-guide.html.

Usage:
  assess.py --frog <export dir> --pages <pages.json> --checks <checks dir> --out <dir>
            --site <name> [--findings findings.json] [--manual manual.json]
            [--proposals judgment/proposals.json] [--precision judgment/precision.json]
            [--crawl-list urls.txt] [--baseline "<what was tested>"] [--meta run-meta.json]
  assess.py --run <run folder>    re-render a run from its run.json (or assess-args.json), with
                                  judgment/proposals.json and precision.json when present and the
                                  run's own date; any flag above overrides

Statuses:
  not_compliant       a confirmed failure: an axe violation of a WCAG-tagged rule, a Playwright
                      failure the reviewer has not dismissed, an open recorded finding, or a
                      manual fail
  compliant           evidence that decides the whole criterion: the standard itself, a site-wide
                      axe pass for 3.1.1, a decisive Playwright check that passed on every sampled
                      template in all three browsers, or a recorded manual pass
  not_applicable      the full-crawl inventory proves the content type is absent, or a manual review
  proposed            the review step proposed a verdict from the evidence, a browser check failed, or
                      a partial browser check passed everywhere (PROPOSED_PASS_CHECKS); a person
                      must confirm it
  needs_manual_check  everything else, with whatever automated evidence exists shown as leads
"""
import argparse
import hashlib
import html
import json
import math
import re
import subprocess
import sys
import time
from collections import defaultdict
from datetime import date
from pathlib import Path
from urllib.parse import unquote, urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parent))
import claims  # noqa: E402
import criteria as C  # noqa: E402
import documents  # noqa: E402
import frog_inputs  # noqa: E402
import guide  # noqa: E402
import jira_draft  # noqa: E402
import transcript  # noqa: E402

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
    "focus-lost-to-body": ("focus",), "auto-moving-content": ("carousel", "slider", "pause", "moving", "animation"),
    "flash-threshold": ("flash", "seizure"), "self-navigation": ("refresh", "reload", "timeout", "redirect"),
    "form-error-text": ("error", "validation"), "form-error-suggestion": ("error", "validation"),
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


def page_reach(paths):
    """Distinct pages and query-string variants. URLs that differ only in their query string (sort,
    filter, facet, search) are one page; the variants are counted apart."""
    paths = {p for p in paths if p}
    return len({p.split("?", 1)[0] for p in paths}), sum("?" in p for p in paths)


def pages_phrase(paths):
    """'1 page, with 48 filter, sort or search variants' style reach text for a set of URLs."""
    distinct, variants = page_reach(paths)
    return n(distinct, "page") + (f", with {n(variants, 'filter, sort or search variant')}" if variants else "")


def crawl_phrase(urls, distinct):
    """'705 distinct pages (784 URLs, including filter, sort and search variants)': query-string
    variants of a page are URLs, not pages."""
    if distinct is None or distinct >= urls:
        return n(urls, "page")
    return f"{distinct} distinct pages ({urls} URLs, including filter, sort and search variants)"


def short_id(*parts):
    return hashlib.sha1("|".join(map(str, parts)).encode()).hexdigest()[:8]


def mapped(issue):
    """Criteria an axe issue bears on: the Guidelines column first, else the rule map.
    Criteria the standard decides (4.1.1) are never failed by a scanner."""
    scs = [s for s in frog_inputs.criteria_in(issue["guidelines"]) if s in C.IDS] or C.AXE_RULE_SC.get(issue["rule"], [])
    return [s for s in scs if s not in C.STANDARD_PASS]


def is_open(finding):
    return finding.get("status_category") != "done" and str(finding.get("status", "")).lower() not in CLOSED


LINK_RELATIONS = ("same", "not_same")


def jira_link_decisions(links, refs, findings):
    """A person's recorded ticket-to-cause links, resolved against this run: ({(cause id, key): relation},
    problems). A link names a cause by id or alias and a ticket by key; one that names neither a cause
    nor a ticket of this run, or has another relation, is a problem, reported and never applied."""
    if isinstance(links, dict):
        links = links.get("links")
    keys = {f.get("key") for f in findings if f.get("key")}
    decided, problems = {}, []
    for link in links or []:
        link = link if isinstance(link, dict) else {}
        ref, key, rel = link.get("cause"), link.get("key"), link.get("relation")
        if rel not in LINK_RELATIONS:
            problems.append(f"{ref} {key}: relation must be one of {', '.join(LINK_RELATIONS)}")
        elif ref not in refs:
            problems.append(f"{ref} {key}: no root cause has this id or alias in this run")
        elif key not in keys:
            problems.append(f"{ref} {key}: no ticket with this key in the findings")
        else:
            decided[(refs[ref]["id"], key)] = rel
    return decided, problems


def decides(finding):
    return finding.get("decides", True) is not False


def is_dismissed(row, dismissed):
    return any(d.get("criterion") == row.get("criterion") and d.get("check") in (None, row.get("check"))
               and d.get("page") in (None, row.get("page")) and d.get("browser") in (None, row.get("browser"))
               for d in dismissed)


def valid_proposal(p):
    return (p.get("criterion") in C.IDS and p.get("proposed") in VERDICTS and p.get("confidence") in CONFIDENCE
            and isinstance(p.get("rationale"), str) and p["rationale"].strip())


def suppressions(manual, precision):
    """Root causes set aside as false positives: manual.json "suppress" entries, and causes the
    precision sample classified as false positives."""
    out = {}
    for item in precision or []:
        if item.get("verdict") == "false_positive" and item.get("id"):
            who = item.get("classified_by") or "a reviewer"
            out[item["id"]] = {"id": item["id"], "reason": item.get("note") or "classified as a false positive",
                               "by": f"precision sample ({who})"}
    for item in manual.get("suppress", []) or []:
        if item.get("id"):
            out[item["id"]] = {"id": item["id"], "reason": item.get("reason") or "set aside by a reviewer",
                               "by": item.get("reviewer") or "manual.json", "date": item.get("date")}
    return out


def reduce(frog, pages_doc, checks, findings, manual, contrast=None, proposals=None, folders=None, precision=None,
           ledger=None, jira_links=None, repro=None, bench=None, not_reproduced=None):
    L = ledger or claims.Ledger()
    pages = frog["pages"]
    npages = len(pages)
    crawled = crawl_phrase(npages, page_reach({path_of(u) for u in pages})[0])
    reps = pages_doc.get("pages", [])
    rep_paths = {r["path"] for r in reps}
    ev = defaultdict(lambda: {"fail": [], "pages": set(), "templates": set(), "sev": [], "leads": [],
                              "findings": [], "known": [], "method": set(),
                              "auto": [], "auto_pages": set(), "auto_states": set(), "auto_evidence": []})
    unmapped = set()
    proposals = {p["criterion"]: p for p in (proposals or []) if valid_proposal(p)}
    suppress = suppressions(manual, precision)

    # 1. Root causes first: axe rules and targets, browser checks and elements, contrast selectors,
    # confident review fails. Causes set aside as false positives decide nothing.
    dismissed = manual.get("dismissals", [])
    kept = [row for row in checks if not (row.get("result") == "fail" and is_dismissed(row, dismissed))]
    all_causes = root_causes(frog, kept, contrast, list(proposals.values()), folders or {}, L, repro=repro, bench=bench)
    refs = cause_refs(all_causes)
    hit = {}  # cause id -> the suppress entry that names it by id or alias
    for ref, entry in suppress.items():
        if ref in refs:
            hit.setdefault(refs[ref]["id"], {**entry, "id": refs[ref]["id"], "matched": ref})
    causes = [c for c in all_causes if c["id"] not in hit]
    set_aside = [{**hit[c["id"]], "title": c["title"], "source": c["source"], "criteria": c["criteria"],
                  "rules": c.get("rules") or [c["rule"]], "target": c.get("target"),
                  "confidence": c["confidence"], "confidence_reason": c["confidence_reason"]}
                 for c in all_causes if c["id"] in hit]
    unmatched = sorted(set(suppress) - set(refs))
    # A reviewer's note on why a cause happens (manual.json "notes"), shown with the cause.
    notes = {}
    for x in manual.get("notes", []) or []:
        if x.get("id") and x.get("note") and x["id"] in refs:
            notes.setdefault(refs[x["id"]]["id"], x)
    for c in causes:
        if c["id"] in notes:
            c["note"] = {k: notes[c["id"]].get(k) for k in ("note", "reviewer", "date")}

    # A cause the reproduction step could not repeat on a fresh, settled page is a lead, not a cause.
    gone = [{**{k: x.get(k) for k in ("id", "source", "check", "title", "criteria", "pages", "browsers", "path")},
             "by_browser": {b: {"page": v["page"], "state": v["state"], "attempts": [
                 {k: a.get(k) for k in ("attempt", "outcome", "observations", "before", "after")} for a in v["attempts"]]}
                 for b, v in x.get("by_browser", {}).items()}} for x in not_reproduced or []]
    for x in gone:
        for sc in x["criteria"]:
            ev[sc]["leads"].append(f"{'Pixel contrast' if x['source'] == 'contrast' else 'Browser check ' + x['check']} on "
                                   f"{x['title']} failed on the first pass but did not reproduce on a fresh, settled page "
                                   f"in {', '.join(x['browsers'])} (see checks/{x['path']})")

    # axe violations of WCAG-tagged rules are confirmed failures; best-practice rules are leads.
    for v in frog["violations"]:
        if not mapped(v) and not C.BEST_PRACTICE_LEADS.get(v["rule"]) and re.search(r"WCAG 2\.[01] AA?\b", v["guidelines"]):
            unmapped.add(v["rule"] or v["issue"])
    by_rule = defaultdict(lambda: {"pages": set(), "n": 0, "issue": "", "sev": []})
    for c in causes:
        if c["source"] != "axe":
            continue
        if c.get("best_practice"):
            if c["criteria"]:
                ev[c["criteria"][0]]["leads"].append(
                    f"Best-practice rule {c['rule']} (advice, not a WCAG failure) flagged {pages_phrase(c['base_pages'])}: {c['title']}")
            continue
        for sc in c["criteria"]:
            for rule in c.get("rules") or [c["rule"]]:
                part = (c.get("per_rule") or {}).get(rule) or {"instances": c["instances"], "title": c["title"],
                                                               "criteria": c["criteria"]}
                if sc not in part["criteria"]:
                    continue
                r = by_rule[(sc, rule)]
                r["pages"] |= set(c["pages"]); r["n"] += part["instances"]; r["issue"] = r["issue"] or part["title"]
                r["sev"].append(c["severity"])
    for (sc, rule), r in by_rule.items():
        e = ev[sc]
        # Each rule's count is a claim checked against the raw axe rows of that rule, so a merged
        # cause's total never stands in for one rule's.
        key, where = f"crit.{sc}.axe.{rule}", f"criterion {sc} evidence"
        sel = {"of": "run.violations", "where": {"rule": rule}, "maps_to": sc, "not_set_aside": True}
        inst = L.count(f"{key}.instances", r["n"], {"count": "items", **sel}, where, "instance")
        distinct, variants = page_reach(r["pages"])
        reach = L.count(f"{key}.pages", distinct, {"count": "distinct_pages", **sel, "key": "url"}, where, "page")
        if variants:
            reach += ", with " + L.count(f"{key}.variants", variants, {"count": "variants", **sel, "key": "url"},
                                         where, "filter, sort or search variant")
        e["fail"].append(f"{r['issue'].rstrip('.')} (axe {rule}: {inst} on {reach})")
        e["pages"] |= r["pages"]; e["sev"] += r["sev"]; e["method"].add("Screaming Frog axe")

    # 2. axe "incomplete": the scanner could not decide; a lead, never a failure.
    inc = defaultdict(lambda: {"pages": set(), "issue": "", "sc": set()})
    for v in frog["incomplete"]:
        scs = mapped(v)
        r = inc[v["rule"] or v["issue"]]; r["pages"].add(v["url"]); r["issue"] = v["issue"]; r["sc"].update(scs)
    for rid, r in inc.items():
        for sc in r["sc"]:
            ev[sc]["leads"].append(f"axe could not decide {rid} on {pages_phrase({path_of(u) for u in r['pages']})} (needs review)")

    # 3. Playwright checks on representative pages and scripted states. A failure is automated
    # evidence only: it proposes a fail that a person confirms. Lead checks never fail.
    cres = defaultdict(lambda: {"pass": set(), "fail": defaultdict(lambda: {"pages": set(), "browsers": set(), "evidence": ""}),
                                "inconclusive": 0, "dismissed": 0, "seen": set(),
                                "combos": set(), "pass_combos": set(), "pass_templates": set(), "pass_states": set()})
    space_only, jumps = set(), set()
    status_states = defaultdict(set)  # status-message check -> the (page, state) pairs it was seen on
    for row in checks:
        if row.get("check") in C.LEAD_CHECKS:
            if row.get("check") in C.STATUS_CHECKS:
                status_states[row["check"]].add((row.get("page"), row.get("state")))
            elif row.get("check") == "focus-order-visual-jump":
                jumps.add((row.get("page"), row.get("state")))
            elif _spec(row).get("spaceOnly") or row.get("result") == "fail":
                space_only.add(str(_spec(row).get("element")))
            continue
        for sc in re.findall(r"\d\.\d\.\d+", str(row.get("criterion", ""))):
            if sc not in C.IDS or sc in C.STANDARD_PASS:
                continue
            c = cres[sc]
            c["seen"].add((row.get("page"), row.get("browser")))
            c["combos"].add((row.get("page"), row.get("state")))
            res = row.get("result")
            if res == "fail" and is_dismissed(row, dismissed):
                c["dismissed"] += 1
                continue
            if res == "fail":
                f = c["fail"][row.get("check", "")]
                f["pages"].add(row.get("page")); f["browsers"].add(row.get("browser"))
            elif res == "inconclusive":
                c["inconclusive"] += 1
            elif res == "pass":
                c["pass"].add((row.get("page"), row.get("browser")))
                c["pass_combos"].add((row.get("page"), row.get("state")))
                c["pass_states"].add((row.get("page"), row.get("state"), row.get("browser")))
                c["pass_templates"].add(row.get("template") or row.get("page"))
    if jumps:
        # A lead for a person: it does not block the 2.4.3 proposed pass, because a jump up the
        # page can be the intended order.
        ev["2.4.3"]["leads"].append(f"Focus moves well up the page within one region on {n(len(jumps), 'sampled page-state')}: "
                                    "see focus-order.json and page-focus-order.png in the evidence folders")
    if status_states["status-message-live"]:
        ev["4.1.3"]["leads"].append(
            f"A live region changed after an interaction on {n(len(status_states['status-message-live']), 'sampled page-state')}: "
            "a proposed pass lead, and a person confirms it is the right message (see the transcripts)")
    if status_states["status-message-silent"]:
        ev["4.1.3"]["leads"].append(
            f"Text appeared after an interaction with no live region on {n(len(status_states['status-message-silent']), 'sampled page-state')}: "
            "a lead for a failure, and a person decides (see the transcripts)")
    if space_only:
        ev["4.1.2"]["leads"].append(f"{n(len(space_only), 'button')} respond to Enter but not Space: a role-expectation "
                                    "note to review, not a keyboard failure")
    browsers_run = {r.get("browser") for r in checks if r.get("browser")}
    # Every sampled page and scripted state the browser checks ran on, in any browser.
    page_states = {(r.get("page"), r.get("state")) for r in checks
                   if r.get("browser") and r.get("check") not in C.LEAD_CHECKS}
    auto = defaultdict(lambda: {"pages": set(), "states": set(), "browsers": set()})
    for c in causes:
        if c["source"] != "browser":
            continue
        for sc in c["criteria"]:
            if sc in C.IDS and sc not in C.STANDARD_PASS:
                a = auto[(sc, c["rule"])]
                a["pages"] |= set(c["base_pages"]); a["states"] |= set(c["state_pages"]); a["browsers"] |= set(c["browsers"])
                ev[sc]["auto_evidence"] += c.get("evidence") or []
    for (sc, check), a in sorted(auto.items()):
        e = ev[sc]
        reach = pages_phrase(a["pages"]) + (f" and {n(len(a['states']), 'scripted state')}" if a["states"] else "")
        e["auto"].append(f"Browser check {check} failed on {reach} [{', '.join(sorted(a['browsers']))}]")
        e["auto_pages"] |= a["pages"]; e["auto_states"] |= a["states"]
    for sc, c in cres.items():
        e = ev[sc]
        if c["inconclusive"]:
            e["leads"].append(f"{n(c['inconclusive'], 'browser check')} inconclusive")
        if c["dismissed"]:
            e["leads"].append(f"{n(c['dismissed'], 'browser-check failure')} dismissed by a reviewer as false positives")
        if not c["fail"] and c["pass"]:
            # Pages and scripted states with at least one passing reading, out of those checked, and
            # the templates they come from: a pass on one page is not a pass on its template.
            e["leads"].append(f"Browser checks passed at least once on {len(c['pass_combos'])} of the "
                              f"{len(c['combos'])} sampled pages and states "
                              f"({n(len(c['pass_templates']), 'template')}) in "
                              f"{', '.join(sorted({b for _, b in c['pass']}))}")

    # 3b. Pixel contrast: text below threshold is a confirmed 1.4.3 failure; border and outline
    # readings are leads for 1.4.11.
    text_causes = [c for c in causes if c["source"] == "contrast"]
    if text_causes:
        e = ev["1.4.3"]
        low = min((c["min_ratio"] for c in text_causes if c.get("min_ratio") is not None), default=None)
        base = set().union(*(c["base_pages"] for c in text_causes))
        states = set().union(*(c["state_pages"] for c in text_causes))
        e["fail"].append(f"Pixel contrast: {n(sum(c['instances'] for c in text_causes), 'text reading')} below threshold on "
                         f"{pages_phrase(base)}" + (f" and {n(len(states), 'scripted state')}" if states else "")
                         + (f", lowest {low:.2f}:1" if low is not None else ""))
        e["pages"] |= base; e["sev"] += [c["severity"] for c in text_causes]; e["method"].add("Pixel contrast")
    samples = [s for g in (contrast or {}).get("groups", []) for s in g.get("samples", [])]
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

    # 5. Proposals: a browser-check failure alone proposes a fail; otherwise the review step's.
    automated = {}
    for cid in C.IDS:
        e = ev[cid]
        if e["auto"] and not (e["fail"] or e["findings"]):
            automated[cid] = {
                "criterion": cid, "proposed": "fail", "confidence": "medium", "source": "automated",
                "rationale": "; ".join(e["auto"]), "evidence": list(dict.fromkeys(e["auto_evidence"]))[:6],
                "pages": sorted(e["auto_pages"]), "states": sorted(e["auto_states"]),
                "confirm_steps": ["Open the evidence folders and repeat each failure by hand",
                                  *(_steps(C.STEPS[cid]))]}
    # A passing check that reads only part of a criterion proposes a pass, never compliant, when it
    # passed on every sampled page and state in all three browsers.
    auto_pass = {}
    for cid, what in C.PROPOSED_PASS_CHECKS.items():
        e = ev[cid]
        if cid in automated or e["fail"] or e["findings"] or not passed_everywhere(cres.get(cid), rep_paths, page_states):
            continue
        auto_pass[cid] = {
            "criterion": cid, "proposed": "pass", "confidence": "medium", "source": "automated",
            "rationale": f"{what}, on all {n(len(rep_paths), 'sampled page')}"
                         + (f" and {n(len(page_states) - len(rep_paths), 'scripted state')}" if len(page_states) > len(rep_paths) else "")
                         + " in Chromium, Firefox and WebKit",
            "evidence": [], "pages": [], "states": [],
            "confirm_steps": ["Repeat the check by hand on two templates", *(_steps(C.STEPS[cid]))]}
    effective = {**{k: {**v, "source": "review"} for k, v in proposals.items()}, **automated, **auto_pass}

    # 6. Manual reviews, newest per criterion. {"confirms": "<criterion>"} adopts the proposal.
    reviews = {}
    for rv in sorted(manual.get("reviews", []), key=lambda r: r.get("date", "")):
        cid = rv.get("criterion") or rv.get("confirms")
        if cid not in C.IDS:
            continue
        if rv.get("confirms") and not rv.get("verdict"):
            prop = effective.get(cid)
            if not prop or prop["proposed"] == "undecided":
                continue
            rv = {**rv, "criterion": cid, "verdict": prop["proposed"],
                  "note": rv.get("note") or f"confirmed the proposed verdict: {prop['rationale']}"}
        reviews[cid] = rv
    confirm_causes(causes, reviews)

    # 7. Inventory for not-applicable decisions.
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
        prop = effective.get(cid)
        manual_fail = rv and rv.get("verdict") == "fail"
        if e["fail"] or e["findings"] or manual_fail:
            parts = list(e["fail"]) + [f"{f.get('key', 'Finding')}: {f.get('summary', '')}" for f in e["findings"]]
            sev = list(e["sev"])
            method = set(e["method"])
            pages_hit = set(e["pages"])
            if manual_fail:
                parts.append(f"Manual review by {rv.get('reviewer', 'a reviewer')} on {rv.get('date', '?')}: {rv.get('note', 'fails')}")
                sev.append(rv.get("severity", "High")); method.add("Manual review")
                if cid in automated:
                    parts += e["auto"]; method.add("Playwright"); pages_hit |= e["auto_pages"]
            elif rv and rv.get("verdict") in ("pass", "not_applicable"):
                conflicts.append(f"{cid}: manual {rv['verdict']} on {rv.get('date', '?')} conflicts with automated failures")
            distinct, variants = page_reach(pages_hit)
            r.update(status="not_compliant", severity=worst(sev) or "Medium", method=" + ".join(sorted(method)),
                     evidence="; ".join(parts), affected_pages=sorted(pages_hit),
                     pages_affected=distinct or None, variants_affected=variants or None,
                     templates_affected=len(e["templates"]) or None)
        elif cid in C.STANDARD_PASS:
            r.update(status="compliant", method="Standard", evidence=C.STANDARD_PASS[cid])
        elif rv and rv.get("verdict") == "pass":
            if cid in automated:
                r["leads"] = r["leads"] + [f"A person overrode these browser-check failures: {'; '.join(e['auto'])}"]
            r.update(status="compliant", method="Manual review",
                     evidence=f"Passed manual review by {rv.get('reviewer', '?')} on {rv.get('date', '?')}"
                              + (f" ({rv['scope']})" if rv.get("scope") else "") + (f": {rv['note']}" if rv.get("note") else ""))
        elif rv and rv.get("verdict") == "not_applicable":
            r.update(status="not_applicable", method="Manual review",
                     evidence=f"Not applicable per {rv.get('reviewer', '?')} on {rv.get('date', '?')}: {rv.get('note', '')}")
        elif cid in C.AXE_SITEWIDE_PASS and axe_everywhere:
            r.update(status="compliant", method="Screaming Frog axe",
                     evidence=f"axe rules {', '.join(C.AXE_SITEWIDE_PASS[cid])} pass on all {crawled} crawled")
        elif cid in C.DECISIVE_CHECKS and decisive(cres.get(cid), rep_paths, browsers_run):
            r.update(status="compliant", method="Playwright (3 browsers)",
                     evidence=f"{C.DECISIVE_CHECKS[cid]} on all {n(len(rep_paths), 'sampled page')} "
                              f"in Chromium, Firefox and WebKit")
        elif cid in automated:
            pr = automated[cid]
            r.update(status="proposed", method="Playwright, awaiting confirmation", evidence=pr["rationale"],
                     proposal={k: pr.get(k) for k in ("proposed", "confidence", "rationale", "evidence", "pages",
                                                      "states", "confirm_steps", "source")},
                     manual_steps="; ".join(pr["confirm_steps"]),
                     affected_pages=sorted(e["auto_pages"]), affected_states=sorted(e["auto_states"]),
                     pages_affected=page_reach(e["auto_pages"])[0] or None,
                     variants_affected=page_reach(e["auto_pages"])[1] or None, states_affected=len(e["auto_states"]) or None)
        elif cid in auto_pass:
            pr = auto_pass[cid]
            r.update(status="proposed", method="Playwright (3 browsers), awaiting confirmation", evidence=pr["rationale"],
                     proposal={k: pr.get(k) for k in ("proposed", "confidence", "rationale", "evidence", "pages",
                                                      "states", "confirm_steps", "source")},
                     manual_steps="; ".join(pr["confirm_steps"]))
        elif cid in C.NOT_APPLICABLE_WHEN_ABSENT and absent(C.NOT_APPLICABLE_WHEN_ABSENT[cid]):
            what = " or ".join(dict.fromkeys(C.ABSENT_PHRASE[c] for c in C.NOT_APPLICABLE_WHEN_ABSENT[cid]))
            r.update(status="not_applicable", method="Screaming Frog inventory",
                     evidence=f"No {what} on any of the {crawled} crawled")
        elif prop and prop["proposed"] != "undecided":
            r.update(status="proposed", method="Review proposal", evidence=prop["rationale"],
                     proposal={**{k: prop.get(k) for k in ("proposed", "confidence", "rationale", "evidence", "pages",
                                                         "element", "jira", "confirm_steps", "severity")},
                               "source": "review"},
                     manual_steps="; ".join(prop.get("confirm_steps") or []) or C.STEPS[cid])
        else:
            if prop:
                e["leads"].append(f"Review could not decide: {prop['rationale']}")
            r.update(status="needs_manual_check", method="Not decided",
                     evidence="; ".join(e["leads"]) or "Automated checks cannot decide this criterion",
                     manual_steps=C.STEPS[cid])
        rows.append(r)

    counts = {s: sum(r["status"] == s for r in rows) for s in STATUSES}
    split = {v: sum(r["status"] == "proposed" and r["proposal"]["proposed"] == v for r in rows)
             for v in ("fail", "pass", "not_applicable")}
    counts.update(proposed_fail=split["fail"], proposed_pass=split["pass"], proposed_not_applicable=split["not_applicable"])
    proven = counts["compliant"] + counts["not_applicable"]
    if counts["not_compliant"]:
        verdict = "Does not conform"
    elif counts["needs_manual_check"] or counts["proposed"]:
        verdict = "Conformance not established"
    else:
        verdict = "Conforms"
    score = {
        "verdict": verdict,
        "complete": not (counts["needs_manual_check"] or counts["proposed"]),
        "proven": proven,
        "failing": counts["not_compliant"],
        "proposed": counts["proposed"],
        "proposed_fail": split["fail"],
        "proposed_pass": split["pass"],
        "proposed_not_applicable": split["not_applicable"],
        "to_check": counts["needs_manual_check"],
        "to_check_with_automated_evidence": sum(1 for r in rows if r["status"] == "needs_manual_check" and r["leads"]),
    }
    report = {
        "standard": "WCAG 2.1 Level AA",
        "summary": counts,
        "score": score,
        "coverage": {
            "pages_crawled": npages,
            "distinct_pages_crawled": page_reach({path_of(u) for u in pages})[0],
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
    decided, link_problems = jira_link_decisions(jira_links, refs, findings)
    match_findings(causes, findings, frog, len({rep["template"] for rep in reps}), decided)
    report["root_causes"] = causes
    report["jira_links_unmatched"] = link_problems
    report["suppressed_causes"] = set_aside
    report["not_reproduced"] = gone
    report["suppress_unmatched"] = unmatched
    report["validation"] = validate(report, findings, list(proposals.values()), precision)
    report["claims"] = L.claims
    return report


def _spec(row):
    try:
        ev = json.loads(row.get("evidence") or "{}")
    except (TypeError, ValueError):
        return {}
    return ev if isinstance(ev, dict) else {}


def confirm_causes(causes, reviews):
    """A person's fail for a criterion confirms the browser-check and review causes behind it."""
    for c in causes:
        if not c.get("provisional"):
            continue
        hit = [reviews[sc] for sc in c["criteria"] if reviews.get(sc, {}).get("verdict") == "fail"]
        if hit:
            c["provisional"] = False
            c.pop("label", None)
            c["severity"] = worst([rv.get("severity") for rv in hit]) or c.get("suggested_severity") or C.UNRATED


def decisive(c, rep_paths, browsers_run):
    if not c or c["fail"] or c["inconclusive"] or not rep_paths or not BROWSERS <= browsers_run:
        return False
    needed = {(p, b) for p in rep_paths for b in BROWSERS}
    return needed <= c["pass"] and needed <= c["seen"]


def passed_everywhere(c, rep_paths, page_states):
    """True when a check has a passing reading for every sampled page and scripted state in all
    three browsers, and no failing or inconclusive reading anywhere."""
    if not c or c["fail"] or c["inconclusive"] or not rep_paths:
        return False
    if not set(rep_paths) <= {p for p, _ in page_states}:
        return False
    return {(p, st, b) for p, st in page_states for b in BROWSERS} <= c["pass_states"]


# ------------------------------------------------------------------ root causes
def _last_compound(target):
    return re.split(r"\s*[>+~]\s*|\s+", target.strip())[-1]


def merge_axe(causes):
    """One defect is one root cause. axe targets that differ only in an ancestor (a row's state
    class) and name the same element on the same pages merge, and widget-structure rules on
    exactly the same pages merge."""
    def fold(group):
        group = sorted(group, key=lambda c: (C.SEVERITY_ORDER.index(c["severity"]), c["id"]))
        head = dict(group[0])
        if len(group) == 1:
            return head
        rules = list(dict.fromkeys(r for c in group for r in c.get("rules") or [c["rule"]]))
        targets = list(dict.fromkeys(c["target"] for c in group))
        # Each rule keeps its own count and title, so a criterion row never repeats the merged total.
        per_rule = {}
        for c in group:
            own = {c["rule"]: {"instances": c["instances"], "title": c["title"], "criteria": c["criteria"]}}
            for rule, part in (c.get("per_rule") or own).items():
                slot = per_rule.setdefault(rule, {"instances": 0, "title": part["title"], "criteria": []})
                slot["instances"] += part["instances"]
                slot["criteria"] = sorted(set(slot["criteria"]) | set(part["criteria"]))
        head.update(
            per_rule=per_rule,
            rules=rules, target="; ".join(targets), criteria=sorted({x for c in group for x in c["criteria"]}),
            instances=sum(c["instances"] for c in group), third_party=any(c["third_party"] for c in group),
            merged_ids=[c["id"] for c in group],
            aliases=[x for c in group for x in [c["id"], *c.get("aliases", [])] if x != head["id"]])
        if len(rules) > 1:
            head["title"] = f"{head['title']} (and {n(len(rules) - 1, 'related rule')} on the same element)"
        if "aria-roles" in rules and {"aria-required-children", "aria-required-parent"} & set(rules):
            # The invalid role sits between the widget and its items: name that defect, not its symptoms.
            head["consequence"] = C.CONSEQUENCE_WIDGET_WRAPPER
        return head

    axe = [c for c in causes if c["source"] == "axe" and not c.get("best_practice")]
    rest = [c for c in causes if c not in axe]
    by_element = defaultdict(list)
    for c in axe:
        by_element[(c["rule"], tuple(c["pages"]), _last_compound(c["target"]))].append(c)
    axe = [fold(g) for g in by_element.values()]
    by_widget = defaultdict(list)
    for c in axe:
        key = ("widget", tuple(c["pages"])) if c["rule"] in C.WIDGET_STRUCTURE_RULES and len(c["pages"]) > 1 else c["id"]
        by_widget[key].append(c)
    return [fold(g) for g in by_widget.values()] + rest


def _hex(rgb):
    return "#" + "".join(f"{int(v):02X}" for v in rgb[:3])


SNAPSHOT_ITEM = re.compile(r'^- (tab|option|menuitem|treeitem) "([^"]*)"(.*)$')


def widget_exposure(cause, check_rows, ledger=None):
    """What Playwright's ARIA snapshot still showed of an invalid widget on a sampled page:
    the items and whether one is selected, so a structural defect is not overstated as a widget
    nobody can use. None when no sampled page carries such items."""
    pages = set(cause["pages"])
    found = defaultdict(lambda: defaultdict(dict))  # page -> browser -> item name -> selected
    role_of = {}
    for row in check_rows:
        if row.get("check") != "control-name-role-state" or row.get("page") not in pages or row.get("state"):
            continue
        m = SNAPSHOT_ITEM.match(str(_spec(row).get("snapshot") or "").strip())
        if m:
            role_of[row["page"]] = m[1]
            found[row["page"]][row.get("browser")][m[2]] = "[selected]" in m[3]
    if not found:
        return None
    page = max(found, key=lambda p: max(len(v) for v in found[p].values()))
    per = found[page]
    names = max(len(v) for v in per.values())
    full = sorted(b for b, v in per.items() if len(v) == names)
    # Each row is a separate read of one control, taken after earlier checks interacted with
    # the page, so several "[selected]" rows do not show simultaneous selection. Only a browser
    # whose reads show exactly one selected item supports a claim about selection.
    single = one_selected(per)
    role = role_of[page]
    L = ledger or claims.Ledger()

    def joined(bs, what):
        src = {"browsers": what, "page": page, "role": role}
        return L.add(f"widget.{page}.{role}.{what}", bs, src, "root cause consequence", "browser",
                     " and ".join(_browsers(bs).rsplit(", ", 1)))
    text = f"Playwright's ARIA snapshot in {joined(full, 'all_items')} still lists all {names} {role}s on {page} by name"
    if single:
        text += f", with one selected {role} in {joined(single, 'one_selected')}"
        for b in sorted(set(per) - set(single)):
            k = sum(per[b].values())
            text += (f"; the run's {_browsers([b])} reads, taken one {role} at a time, showed "
                     + (f"every {role}" if k == len(per[b]) else f"{k} {role}s" if k else f"no {role}")
                     + " as selected (see Cause)")
    return text + "."


def one_selected(per):
    """Browsers whose reads of a widget's items show exactly one selected item."""
    return sorted(b for b, v in per.items() if sum(v.values()) == 1)


def root_causes(frog, check_rows, contrast, proposals, folders, ledger=None, repro=None, bench=None):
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
                "criteria": v["criteria"], "pages": paths, "base_pages": paths, "state_pages": [],
                "templates": v["templates"], "pages_affected": len(paths), "states_affected": 0,
                "templates_affected": len(v["templates"]),
                "instances": v["instances"], "third_party": v["third_party"], "evidence": [],
                "per_rule": {v["rule"]: {"instances": v["instances"], "title": v["issue"], "criteria": v["criteria"]}},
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
            "best_practice": True, "label": ADVICE, "criteria": [lead] if lead else [], "pages": sorted(b["pages"]),
            "base_pages": sorted(b["pages"]), "state_pages": [],
            "templates": sorted(b["templates"]), "pages_affected": len(b["pages"]), "states_affected": 0,
            "templates_affected": len(b["templates"]),
            "instances": b["instances"], "third_party": b["third_party"], "evidence": [],
        })
    causes = merge_axe(causes)
    for c in causes:
        if set(c.get("rules") or [c["rule"]]) & C.WIDGET_STRUCTURE_RULES and (seen := widget_exposure(c, check_rows, ledger)):
            c["consequence"] = f"{c['consequence'].rstrip('.')}. {seen}"
    import confidence
    import repro as R
    readings = defaultdict(list)  # (check, page, element) -> (browser, result) for the agreement signal
    for r in check_rows:
        readings[(r.get("check"), r.get("page"), R.element_key(r)[1])].append((r.get("browser"), r.get("result")))
    repro_of = {x["id"]: x for x in (repro or {}).get("causes", [])}
    for g in issues.group_checks([r for r in check_rows if r.get("check") not in C.LEAD_CHECKS], folders):
        failing = [r for r in check_rows if R.members_of({"check": g["check"], "members": g["members"],
                                                          "templates": g["templates"], "merged": "examples" in g}, r)]
        elements = {(r.get("page"), R.element_key(r)[1]) for r in failing}
        causes.append({
            "id": f"check-{g['check']}-{short_id(g['check'], g['fingerprint'])}", "source": "browser",
            "aliases": [f"check-{g['check']}-{short_id(g['check'], g['subject'], *g['templates'])}"]
                       + [f"check-{g['check']}-{short_id(g['check'], issues.fingerprint(m))}" for m in g["members"]],
            "_raw": g["subject"],
            "rule": g["check"], "title": g["subject"], "examples": g.get("examples", []),
            "consequence": C.CONSEQUENCE_CHECK.get(g["check"], g["check"]), "severity": C.UNRATED, "provisional": True,
            "label": "Found by browser check, awaiting confirmation",
            "criteria": g["criteria"], "pages": g["pages"], "base_pages": g["base_pages"], "state_pages": g["state_pages"],
            "templates": g["templates"], "pages_affected": g["pages_affected"], "states_affected": g["states_affected"],
            "templates_affected": g["templates_affected"],
            "instances": g["instances"], "browsers": g["browsers"], "states": g["states"], "third_party": False,
            "evidence": g["evidence_folders"], "sample": g["sample_evidence"],
            "agreement": confidence.agreement([x for page, el in elements for x in readings[(g["check"], page, el)]]),
        })
    for g in issues.group_contrast(contrast):
        key = (g["selector"], tuple(g["foreground"]))
        read = [(s.get("browser"), s.get("result")) for grp in (contrast or {}).get("groups", [])
                if grp.get("criterion") == "1.4.3" and grp.get("kind", "text") == "text"
                and R.contrast_key(grp.get("selector"), grp.get("foreground")) == key
                for s in grp.get("samples", []) if s.get("page") in set(g["pages"])]
        ratio = f"lowest {g['min_ratio']}:1 against {g['threshold']}:1" if g["min_ratio"] is not None else ""
        if ratio and len(g["foreground"]) >= 3 and len(g.get("min_background") or []) >= 3:
            ratio += f", {_hex(g['foreground'])} text on {_hex(g['min_background'])}"
        causes.append({
            "id": f"contrast-{short_id(g['selector'], g['foreground'])}", "source": "contrast", "rule": "pixel-contrast",
            "title": f"{', '.join(repr(t) for t in g['texts'][:2])} ({g['selector']})",
            "consequence": f"{C.CONSEQUENCE_CHECK['pixel-contrast']}: {ratio}",
            "severity": C.contrast_severity(g["min_ratio"]), "provisional": False, "min_ratio": g["min_ratio"],
            "criteria": [g["criterion"]], "pages": g["pages"], "base_pages": g["base_pages"], "state_pages": g["state_pages"],
            "templates": g["templates"], "pages_affected": g["pages_affected"], "states_affected": g["states_affected"],
            "templates_affected": g["templates_affected"],
            "instances": g["instances"], "browsers": g["browsers"], "states": g["states"], "third_party": False,
            "evidence": g["crops"], "agreement": confidence.agreement(read),
        })
    for p in proposals:
        if p["proposed"] == "fail" and p["confidence"] == "high" and p.get("pages") and p.get("element"):
            causes.append({
                "id": f"review-{p['criterion']}", "source": "review", "rule": p["criterion"], "title": p["element"],
                "consequence": p["rationale"], "severity": C.UNRATED, "suggested_severity": p.get("severity"),
                "provisional": True,
                "label": "Found by review, awaiting confirmation", "criteria": [p["criterion"]],
                "pages": p["pages"], "base_pages": p["pages"], "state_pages": [], "templates": [],
                "pages_affected": len(p["pages"]), "states_affected": 0, "templates_affected": None,
                "instances": len(p["pages"]), "third_party": False, "evidence": p.get("evidence") or [],
                "cited_jira": p.get("jira") or [], "confirm_steps": p.get("confirm_steps") or [],
            })
    for c in causes:
        # A page counts once however many filter, sort or search variants of it were crawled.
        c["pages_affected"], c["variants_affected"] = page_reach(c["base_pages"])
        if c["templates_affected"] is None:
            tmpl = {template_key(frog["pages"][u]) for u in frog["pages"] if path_of(u) in set(c["pages"])}
            c["templates"], c["templates_affected"] = sorted(tmpl), len(tmpl) or None
    for c in causes:
        if c["id"] in repro_of:
            x = repro_of[c["id"]]
            c["repro"] = {"reproduced": x["reproduced"], "path": x.get("path"),
                          "browsers": {b: v["reproduced"] for b, v in x.get("by_browser", {}).items()}}
            if x["reproduced"] == "inconclusive":
                c["label"] = (c.get("label") or "") + (" · " if c.get("label") else "") + "Reproduction inconclusive"
    confidence.attach(causes, bench)
    unique_ids(causes)
    order = {s: i for i, s in enumerate(C.SEVERITY_ORDER)}
    # Within a severity, the causes the evidence supports best come first.
    return sorted(causes, key=lambda c: (order.get(c["severity"], 9), -confidence.RANK[c["confidence"]],
                                         -(c["templates_affected"] or 0), -c["pages_affected"], c["id"]))


def unique_ids(causes):
    """Aliases are listed once and never repeat the id. Causes that would share an id (two subjects
    that differ only in a counter) each take a suffix from their own raw subject, so the suffix does
    not depend on which other causes the run found; a repeat after that takes a counter in raw order."""
    by_id = defaultdict(list)
    for c in causes:
        by_id[c["id"]].append(c)
    for group in by_id.values():
        if len(group) > 1:
            for c in group:
                c["id"] = f"{c['id']}-{short_id(c.get('_raw') or c['title'])[:4]}"
    by_id = defaultdict(list)
    for c in causes:
        by_id[c["id"]].append(c)
    for cid, group in by_id.items():
        for i, c in enumerate(sorted(group, key=lambda c: (str(c.get("_raw") or ""), c["title"])), 1):
            if i > 1:
                c["id"] = f"{cid}-{i}"
    for c in causes:
        c.pop("_raw", None)
        c["aliases"] = [a for a in dict.fromkeys(c.get("aliases") or []) if a != c["id"]]


def cause_refs(causes):
    """Every id and alias a decision (suppress, note, precision item) may name, mapped to its cause.
    A current id always beats an alias."""
    refs = {c["id"]: c for c in causes}
    for c in causes:
        for a in c["aliases"]:
            refs.setdefault(a, c)
    return refs


ADVICE = "Advice, not a WCAG failure (axe best practice)"
BENCHMARK_PRECISION = Path(__file__).resolve().parent.parent / "benchmark" / "precision.json"
GENERIC = {"unnamed", "moves", "focus", "elements", "element", "input", "button", "with", "from", "that", "this",
           "more", "learn", "link", "links", "stops", "forward", "backward", "node", "page", "path", "depth",
           "controls", "expanded", "true", "false", "image", "template"}


def cause_words(cause):
    text = " ".join([cause["title"], *cause.get("examples", [])]).lower()
    return set(re.findall(r"[a-z]{4,}", text)) - GENERIC


def component_words(finding):
    return set(re.findall(r"[a-z]{4,}", str(finding.get("component") or "").lower())) - GENERIC


def element_words(cause):
    """Words in an axe cause's selector and snippet, split at hyphens and class dots."""
    text = " ".join(str(cause.get(k) or "") for k in ("target", "sample")).lower()
    return set(re.findall(r"[a-z]{4,}", text))


# Element types a ticket can name, and the tags and accessibility roles of a browser-check element.
TICKET_TYPES = {"button": "button", "buttons": "button", "link": "link", "links": "link",
                "dropdown": "combobox", "dropdowns": "combobox", "select": "combobox", "combobox": "combobox",
                "field": "textbox", "fields": "textbox", "input": "textbox", "inputs": "textbox",
                "textbox": "textbox", "checkbox": "checkbox", "checkboxes": "checkbox"}
TAG_TYPES = {"BUTTON": "button", "A": "link", "SELECT": "combobox", "INPUT": "textbox", "TEXTAREA": "textbox"}


def ticket_types(finding):
    text = f"{finding.get('summary', '')} {finding.get('component', '')}".lower()
    return {TICKET_TYPES[w] for w in re.findall(r"[a-z]+", text) if w in TICKET_TYPES}


def cause_types(cause):
    """Element types a browser-check cause names: from the sample's tag or accessibility snapshot.
    Empty when the cause groups several elements, so nothing is ruled out."""
    if re.match(r"\d+ elements on ", cause.get("title") or ""):
        return set()
    sample = cause.get("sample") or {}
    if isinstance(sample, str):
        try:
            sample = json.loads(sample)
        except ValueError:
            return set()
    if not isinstance(sample, dict):
        return set()
    out = set()
    for el in (sample, sample.get("expected") or {}, sample.get("active") or {}):
        if not isinstance(el, dict):
            continue
        if m := re.match(r"- (button|link|combobox|textbox|checkbox)\b", str(el.get("snapshot") or "")):
            out.add(m[1])
        elif el.get("tag") in TAG_TYPES:
            out.add(TAG_TYPES[el["tag"]])
    return out


def match_findings(causes, findings, frog, sampled_templates, decided=None):
    """Attach recorded findings (Jira keys), open and closed, to the root causes they describe. An open
    match goes in the cause's "jira". A cause matched only by closed findings keeps their keys in
    "regression_of": a possible regression a person confirms, not a new defect. A person's recorded
    link overrides the heuristics: "same" forces the match and "not_same" forbids it."""
    decided = decided or {}
    from templates import template_key
    template_of = {path_of(u): template_key(p) for u, p in frog["pages"].items()}
    axe_rows = frog["violations"] + frog["incomplete"]
    for c in causes:
        c["jira"], c["regression_of"] = [], []
        rpaths, rtemplates = set(c["pages"]), set(c["templates"])
        for f in findings:
            if not f.get("key") or decided.get((c["id"], f["key"])) == "not_same":
                continue
            fpaths = {p for p in f.get("pages") or [] if isinstance(p, str)}
            ftemplates = {template_of[p] for p in fpaths if p in template_of}
            text = f"{f.get('summary', '')} {f.get('component', '')}".lower()
            shared = bool(re.search(r"\[global|header|footer", text)) and (c["templates_affected"] or 0) * 2 >= sampled_templates
            same_page = bool(fpaths & rpaths)
            if c["source"] == "review":
                hit = f["key"] in c.get("cited_jira", [])
            elif c["source"] == "axe":
                # The rule is specific, so a ticket on another page of the same template counts. A
                # rule like color-contrast covers many elements on one page, though: when the
                # component a ticket names is another element axe recorded for that rule on the
                # ticket's pages (as a violation or a lead), the ticket describes that element. A
                # best-practice entry is the whole rule, so every element of it is its own.
                rules = set(c.get("rules") or [c["rule"]]) & set(f.get("axe_rules") or [])
                component = component_words(f)
                elsewhere = not c.get("best_practice") and component and not component & element_words(c) and any(
                    component & set(re.findall(r"[a-z]{4,}", f"{row['location']} {row['html']}".lower()))
                    for row in axe_rows if row["rule"] in rules and path_of(row["url"]) in fpaths)
                hit = bool(rules) and (same_page or bool(ftemplates & rtemplates) or not fpaths or shared) and not elsewhere
            else:
                # Browser checks and contrast are generic, so they need the same page, or a shared
                # header or footer component seen on at least half the sampled templates.
                # On the same page, the ticket must also name something the cause names, or the same
                # kind of element.
                # A ticket that names another kind of element (filter buttons against an unlabelled
                # drop-down) describes a different defect, even on the same page.
                words = CHECK_WORDS.get(c["rule"], ())
                cause_tmpl = [template_of.get(p) for p in c["pages"]]
                local = bool(cause_tmpl) and sum(t in ftemplates for t in cause_tmpl) * 2 >= len(cause_tmpl)
                named, seen = ticket_types(f), cause_types(c)
                hit = (bool(set(f.get("criteria") or []) & set(c["criteria"])) and any(w in text for w in words)
                       and not (named and seen and not named & seen)
                       and (shared or same_page and (bool(cause_words(c) & set(re.findall(r"[a-z]{4,}", text)))
                                                     # or the ticket names the same kind of element
                                                     # ("filter buttons" for a button with no focus
                                                     # change) and the cause is local to the ticket's
                                                     # template, not a control seen across the site
                                                     or bool(named & seen) and local)))
            if hit or decided.get((c["id"], f["key"])) == "same":
                (c["jira"] if is_open(f) else c["regression_of"]).append(f["key"])
        if c["jira"]:
            c["regression_of"] = []
        c["new"] = not c["jira"] and not c["regression_of"]


# ------------------------------------------------------------------ validation
RATED = ("Critical", "High", "Medium")


# A precision row classified by someone other than the model and not unrecorded was classified by a person.
NOT_PERSON = ["model", None, ""]


def validate(report, findings, proposals, precision):
    """Compare automated and proposed results with recorded findings used as an answer key.
    The reviewers who proposed verdicts could see these findings, so the result is a match count,
    not the recall of an independent test."""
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
        # A matched issue counts as found under a criterion only when the evidence that matched it
        # supports that criterion, so a ticket naming 2.4.7 and 4.1.2 matched by a focus cause is
        # found under 2.4.7 and not under 4.1.2.
        supports = {sc for c in causes if f["key"] in c["jira"] for sc in c["criteria"]}
        supports |= {p["criterion"] for p in proposals if p["proposed"] == "fail" and f["key"] in (p.get("jira") or [])}
        issues_out.append({"key": f["key"], "summary": f.get("summary", ""), "criteria": f.get("criteria", []),
                           "detectability": f.get("detectability", ""), "found": bool(found), "found_by": found,
                           "found_criteria": sorted(supports & set(f.get("criteria", []))),
                           "criterion_status": {sc: status.get(sc) for sc in f.get("criteria", [])}})
    per = {}
    for cid in C.IDS:
        if cid in C.STANDARD_PASS:
            # Met by definition: a ticket that names it is never a miss against it.
            continue
        known = [i for i in issues_out if cid in i["criteria"]]
        new = [c for c in causes if c["new"] and cid in c["criteria"] and c["severity"] in RATED]
        if known or new:
            hit = sum(cid in i["found_criteria"] for i in known)
            per[cid] = {"known": len(known), "found": hit, "missed": len(known) - hit, "new": len(new),
                        "status": status.get(cid)}
    scoped = [i for i in issues_out if i["criteria"]]
    sample = [s for s in (precision or []) if s.get("verdict") in ("true_positive", "false_positive", "uncertain")]
    tp = sum(s["verdict"] == "true_positive" for s in sample)
    carried = defaultdict(int)
    for s in sample:
        if s.get("carried_from"):
            carried[str(s["carried_from"])] += 1
    fp = sum(s["verdict"] == "false_positive" for s in sample)
    by_source = defaultdict(int)
    for s in sample:
        src = s.get("source") or {"check": "browser", "bp": "axe"}.get(s["id"].split("-", 1)[0], s["id"].split("-", 1)[0])
        by_source[src if src in SOURCE_SHORT else "other"] += 1
    new = [c for c in causes if c["new"] and c["severity"] in RATED]
    return {
        "answer_key": "open, relevant Jira issues",
        "independent": False,
        "note": "The reviewers who proposed verdicts could see these Jira issues; this is a match count, "
                "not the recall of an independent test.",
        "issues": issues_out,
        "known": len(issues_out),
        "found": sum(i["found"] for i in issues_out),
        "known_with_criteria": len(scoped),
        "found_with_criteria": sum(i["found"] for i in scoped),
        "per_criterion": per,
        "precision_sample": {"size": len(sample), "true_positive": tp, "false_positive": fp,
                             "uncertain": sum(s["verdict"] == "uncertain" for s in sample),
                             "precision": round(tp / (tp + fp), 3) if tp + fp else None,
                             "classified_by": sorted({s.get("classified_by") or "unrecorded" for s in sample}),
                             "by_classifier": {"model": sum(s.get("classified_by") == "model" for s in sample),
                                               "person": sum(s.get("classified_by") not in NOT_PERSON for s in sample)},
                             "by_source": dict(by_source), "carried_from": dict(carried), "items": sample},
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
METER = {"Critical": 4, "High": 3, "Medium": 2, "Low": 1, C.UNRATED: 0}
SEV_LABEL = {C.UNRATED: "Unrated until confirmed"}
JIRA = "https://velir.atlassian.net/browse/"
E = html.escape


def _fmt_date(value):
    d = date.fromisoformat(value)
    return f"{d.day} {d.strftime('%B %Y')}"


def _browsers(names):
    return ", ".join({"webkit": "WebKit"}.get(b, b.capitalize()) for b in names)


def _steps(text):
    return [s.strip() for s in (text or "").split(";") if s.strip()]


SOURCE_SHORT = {"axe": "axe", "contrast": "contrast", "browser": "browser check", "review": "review"}


def reach_of(c, ledger=None):
    """Pages and scripted states counted separately, then templates, each a claim on the cause's own lists."""
    L = ledger or claims.Ledger()
    ref, key, where = f"root_causes[id={c['id']}]", f"cause.{c['id']}", "root cause reach"

    def claim(field, how, of, word):
        return L.count(f"{key}.{field}", c[f"{field}_affected"], {"count": how, "of": f"{ref}.{of}"}, where, word)
    bits = []
    if c.get("pages_affected"):
        bits.append(claim("pages", "distinct_pages", "base_pages", "page") + (
            f", with {claim('variants', 'variants', 'base_pages', 'filter, sort or search variant')},"
            if c.get("variants_affected") else ""))
    if c.get("states_affected"):
        bits.append(claim("states", "distinct", "state_pages", "scripted state"))
    text = " and ".join(bits) or "no page"
    return text + (f" across {claim('templates', 'distinct', 'templates', 'template')}" if c.get("templates_affected") else "")


# Counts a proposal's rationale takes from the run instead of hard-coding them, so a proposal
# carried into a later run cannot keep stale numbers: {{rows:<check>:<result>[:<browser>]}},
# {{combos:<check>[:<result>]}} (distinct page-and-state combinations), {{clean:<check>}} (combinations
# where every reading passed), {{pages:<check>[:<result>]}} and {{timeouts}}.
TOKEN = re.compile(r"\{\{\s*([a-z]+)((?::[A-Za-z0-9_.-]+)*)\s*\}\}")
TOKEN_ARGS = {"rows": (2, 3), "combos": (1, 2), "clean": (1, 1), "pages": (1, 2), "timeouts": (0, 0)}


def token_problems(text):
    bad = []
    for m in TOKEN.finditer(text or ""):
        args = [a for a in m[2].split(":") if a]
        low, high = TOKEN_ARGS.get(m[1], (None, None))
        if low is None or not low <= len(args) <= high:
            bad.append(m[0])
    if re.search(r"\{\{(?![^{}]*\}\})", TOKEN.sub("", text or "")):
        bad.append("an unclosed {{")
    return bad


def run_counts(text, rows, timeouts):
    """Fill a rationale's run-data tokens from the browser-check rows and the timeouts."""
    def one(m):
        kind, args = m[1], [a for a in m[2].split(":") if a]
        if kind == "timeouts":
            return "; ".join(timeout_phrase(t) for t in timeouts) or "no browser timeouts"
        check, *rest = args
        sel = [r for r in rows if r.get("check") == check and (not rest or r.get("result") == rest[0])]
        if kind == "rows":
            sel = [r for r in sel if len(rest) < 2 or r.get("browser") == rest[1]]
            return f"{len(sel):,}"
        if kind == "combos":
            return f"{len({(r.get('page'), r.get('state')) for r in sel}):,}"
        if kind == "clean":
            combos = {(r.get("page"), r.get("state")) for r in sel}
            dirty = {(r.get("page"), r.get("state")) for r in sel if r.get("result") != "pass"}
            return f"{len(combos - dirty):,}"
        return f"{len({r.get('page') for r in sel}):,}"
    return TOKEN.sub(one, text or "")


def timeout_phrase(t):
    others = _browsers(t["completed_in"])
    return (f"{n(t['count'], _browsers([t['browser']]) + ' timeout')}"
            + (f" (the same pages completed in {others.replace(', ', ' and ')})" if others else " (not assessed in another browser)"))


# What each status count claims, evaluated on the criterion rows.
STATUS_SOURCE = {k: {"count": "items", "of": "criteria", "where": {"status": k}} for k in STATUSES}
STATUS_SOURCE.update({f"proposed_{v}": {"count": "items", "of": "criteria",
                                        "where": {"status": "proposed", "proposal.proposed": v}}
                      for v in ("fail", "pass", "not_applicable")})


def status_count(counts, key, ledger=None, word=None):
    return (ledger or claims.Ledger()).count(f"summary.{key}", counts[key], STATUS_SOURCE[key], "first screen", word)


def next_step(counts, ledger=None):
    return (f"Next: a person confirms or overrides the {status_count(counts, 'proposed', ledger, 'proposed verdict')} and decides the "
            f"{status_count(counts, 'needs_manual_check', ledger)} unassessed criteria with the expert guide, {WORKSHEET}; "
            "developers fix the confirmed barriers.")


WORKSHEET = guide.FILE


def barriers(causes, counts, anchor, limit=5, ledger=None):
    """The first screen: the top confirmed barriers in plain language. The next step sits in the
    assessment-state strip above, so it is on the first screen at phone width."""
    top = [c for c in causes if not c.get("provisional") and not c.get("best_practice") and not c.get("third_party")
           and c["severity"] in ("Critical", "High", "Medium")][:limit]
    if not top:
        return '    <p class="lede">No confirmed barriers.</p>\n'
    items = []
    for c in top:
        crit = ", ".join(f'<a href="{anchor(x)}">{x}</a>' for x in c["criteria"])
        example = f" Example page: {E(c['pages'][0])}" if c["pages"] else ""
        items.append(f"""
        <li class="item">
          <p class="item__key"><strong>{E(c["severity"])}</strong><span class="item__crit">{crit}</span></p>
          <div class="item__body">
            <h3 class="item__h">{E(c["consequence"].rstrip("."))}.</h3>
            <p class="muted">Affects {E(reach_of(c, ledger))}.{example}</p>
          </div>
        </li>""")
    return (f"""    <section aria-labelledby="top-h">
      <h2 class="section" id="top-h">Top confirmed barriers</h2>
      <ol class="items">{"".join(items)}
      </ol>
      <p class="muted">Severity for an axe finding is axe-core's impact level for that kind of defect, not a test of the affected feature; each entry says what was observed.</p>
    </section>

""")


def pdf_report(out):
    """Print report.html to report.pdf with scripts/checks/pdf.mjs; a failure warns, it does not stop the run."""
    checks = Path(__file__).resolve().parent / "checks"
    if not (checks / "node_modules").is_dir():
        print(f"assess: report.pdf skipped; run npm ci in {checks} first", file=sys.stderr)
        return
    p = subprocess.run(["node", str(checks / "pdf.mjs"), str(out / "report.html"), str(out / "report.pdf")],
                       cwd=checks, capture_output=True, text=True)
    if p.returncode:
        print(f"assess: report.pdf failed: {(p.stderr or p.stdout).strip()[-400:]}", file=sys.stderr)


DOCS = "run.document_results"


def documents_line(d, L, where):
    """The coverage line's documents: '594 documents checked, 410 with failures (608 URLs; 14 not checked)'."""
    checked = L.count("documents.checked", d["checked"], {"count": "items", "of": DOCS, "where": {"status": "checked"}},
                      where, "document")
    failing = L.count("documents.with_failures", d["with_failures"],
                      {"count": "items", "of": DOCS, "where": {"status": "checked", "failures": "!empty"}}, where)
    urls = L.count("documents.urls", d["urls"], {"count": "sum_len", "of": DOCS, "key": "urls"}, where, "URL")
    rest = (f"; {L.count('documents.not_checked', d['not_checked'], {'count': 'items', 'of': DOCS, 'where': {'status': {'not_in': ['checked']}}}, where)} not checked"
            if d["not_checked"] else "")
    return f'<strong>{checked}</strong> checked, {failing} with failures (from {urls}{rest}; see <a href="#docs-h">Documents</a>)'


def transcript_links(r):
    """Links to a few page-state transcripts for a criterion row: what the browser exposes to assistive technology."""
    t = r.get("transcripts")
    if not t:
        return ""
    links = ", ".join(f'<a href="{E(x["txt"])}">{E(x["label"])}</a>' for x in t)
    return f'<p class="muted">Transcripts ({E(transcript.LABEL.rstrip("."))}): {links}.</p>'


def doc_lead(r, L):
    """A criterion row's lead from the documents: they never change its status."""
    k = r.get("documents_failing")
    if not k:
        return ""
    t = L.count(f"crit.{r['id']}.documents", k, {"count": "items", "of": DOCS, "where": {"failed_criteria": {"has": r["id"]}}},
                "criteria table", "document")
    return f' <span class="muted">{t} {"fails" if k == 1 else "fail"} this; see <a href="#docs-h">Documents</a>.</span>'


def documents_section(d, anchor, meter, L, shown=10):
    """One entry per document check, failures by severity and then leads, each listing the documents it affects."""
    where = "documents"
    types = ", ".join(f"{k} {t}" for t, k in sorted(d["types"].items(), key=lambda x: -x[1]))
    out = [f"""    <section aria-labelledby="docs-h">
      <h2 class="section" id="docs-h">Documents</h2>
      <p class="lede">Every document the pages link to was fetched from the local copy and checked once per unique file: {L.count("documents.section_checked", d["checked"], {"count": "items", "of": DOCS, "where": {"status": "checked"}}, where, "document")} ({E(types)}), of which {L.count("documents.section_failing", d["with_failures"], {"count": "items", "of": DOCS, "where": {"status": "checked", "failures": "!empty"}}, where)} fail at least one check. Identical files at several addresses count once. This is an {E(d["limit"])}: it reads tags, title, language, alternative text, extractable text, encryption and form-field names, not reading order, colour or whether a text alternative is accurate. Documents do not change the 50-criterion board; each criterion they fail lists them as a lead.</p>
      <p class="muted">Severity: an untagged PDF, a PDF with no extractable text and encryption that blocks assistive technology are High; a missing title, language, image text alternative or form-field name is Medium. Leads are not failures. {"veraPDF (PDF/UA-1) also ran; its result is a lead." if d.get("veraPDF") else "veraPDF was not installed, so no PDF/UA-1 validation ran."} {n(len(d.get("sample") or []), "document")} with failures are in the expert guide for a person to confirm the checker's accuracy.</p>
"""]
    fails = [c for c in d["causes"] if not c["lead"]]
    leads = [c for c in d["causes"] if c["lead"]]
    for sev in C.SEVERITY_ORDER:
        grp = [c for c in fails if c["severity"] == sev]
        if grp:
            out.append(f'      <h3 class="sevhead">{meter(sev)}{sev} <span class="sevhead__n">{n(len(grp), "document check")}</span></h3>\n')
            out.append(_doc_causes(grp, anchor, L, shown, "failures"))
    if leads:
        out.append('      <h3 class="subhead">Leads to check</h3>\n' + _doc_causes(leads, anchor, L, shown, "leads"))
    if d["not_checked"]:
        lis = "".join(f"<li>{E(reason)}: {L.count(f'documents.reason.{i}', k, {'count': 'items', 'of': DOCS, 'where': {'reason': reason}}, where)}</li>"
                      for i, (reason, k) in enumerate(d["not_checked_reasons"].items()))
        out.append(f'      <h3 class="subhead">Not checked</h3>\n      <ul>{lis}</ul>\n')
    out.append("      <p class=\"muted\">documents.json in the run folder lists every document, every address it was found at and every check's result.</p>\n    </section>\n\n")
    return "".join(out)


def _doc_causes(group, anchor, L, shown, field):
    items = []
    for c in group:
        crit = ", ".join(f'<a href="{anchor(x)}">{x}</a>' for x in c["criteria"])
        k = L.count(f"documents.{c['check']}", c["documents_affected"],
                    {"count": "items", "of": DOCS, "where": {"status": "checked", field: {"has": c["check"]}}},
                    "documents", "document")
        types = ", ".join(f"{v} {t}" for t, v in sorted(c["types"].items(), key=lambda x: -x[1]))
        lis = "".join(
            f'<li><a href="{E(x["file"] or x["urls"][0])}">{E(unquote(Path(urlsplit(x["urls"][0]).path).name) or x["urls"][0])}</a>'
            + (f' (and {n(len(x["urls"]) - 1, "other address", )})' if len(x["urls"]) > 1 else "")
            + f' <span class="muted">{E(x["detail"])}</span></li>' for x in c["documents"][:shown])
        more = f'<p class="muted">And {len(c["documents"]) - shown} more in documents.json.</p>' if len(c["documents"]) > shown else ""
        items.append(f"""
        <li class="item">
          <p class="item__key"><span class="item__crit">{crit}</span></p>
          <div class="item__body">
            <h4>{E(c["consequence"].rstrip("."))}.</h4>
            <p>{E(c["title"])}: {k} ({E(types)}).</p>
            <ul class="doclist">{lis}</ul>{more}
          </div>
        </li>""")
    return '      <ol class="items">' + "".join(items) + "\n      </ol>\n"


def render(report, template):
    T = template
    rows, counts, score, cov = report["criteria"], report["summary"], report["score"], report["coverage"]
    npages = cov["pages_crawled"]
    causes = report.get("root_causes", [])
    val = report.get("validation")
    m = report.get("meta", {})
    # Every number printed in the key places comes from a claim; main() verifies them all.
    L = claims.Ledger()
    for c in report.get("claims") or []:
        L.by_id[c["id"]] = c

    def sc(key, word=None):
        return status_count(counts, key, L, word)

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
    if score.get("complete", not (counts["proposed"] or counts["needs_manual_check"])):
        state = f"assessment complete: {sc('not_compliant')} failing, {met} met or not applicable"
    else:
        # Proposed passes and not-applicables are counted in the verdict strip below.
        state = (f"assessment incomplete: {sc('not_compliant')} confirmed failing, "
                 f"{sc('proposed_fail')} proposed failing, {sc('needs_manual_check')} unassessed")
    nxt = E(next_step(counts, L)).replace(WORKSHEET, f'<a href="{WORKSHEET}">{WORKSHEET}</a>')
    verdict = L.add("verdict", score["verdict"], {"verdict": "criteria"}, "first screen", "verdict")
    out = [head, f"""<div class="progress" role="region" aria-label="Assessment state">
    <p class="progress__verdict">{E(verdict)}</p>
    <div class="progress__bar" aria-hidden="true">
      <span class="seg seg--fail" style="flex-grow:{counts["not_compliant"]}"></span><span class="seg seg--proposed" style="flex-grow:{counts["proposed"]}"></span><span class="seg seg--check" style="flex-grow:{counts["needs_manual_check"]}"></span><span class="seg seg--pass" style="flex-grow:{met}"></span>
    </div>
    <p class="progress__counts">{E(state[0].upper() + state[1:])}</p>
    {"" if score.get("complete") else f'<p class="progress__counts"><strong>{nxt}</strong></p>'}
  </div>

  <main id="main" class="page-body">
"""]

    # Coverage comes first.
    docs, crashes, disc = cov.get("documents_not_assessed"), cov.get("crashes"), cov.get("pages_discovered")
    reps = report["representatives"]
    distinct = cov.get("distinct_pages_crawled")
    where = "coverage line"
    urls = L.count("coverage.urls", npages, {"count": "items", "of": "run.urls"}, where)
    if distinct is not None:
        dist = L.count("coverage.distinct_pages", distinct, {"count": "distinct_pages", "of": "run.urls"}, where)
    if disc is not None:
        disc_t = L.count("coverage.discovered", disc, {"count": "items", "of": "run.crawl_list"}, where)
    templates = L.count("coverage.templates", cov["templates_sampled"],
                        {"count": "distinct", "of": "representatives", "key": "template"}, where)
    rep_pages = L.count("coverage.representative_pages", len(reps), {"count": "items", "of": "representatives"}, where, "page")
    if cov.get("states"):
        states_t = L.count("coverage.states", cov["states"], {"count": "distinct", "of": "run.check_rows", "key": ["page", "state"],
                                                              "where": {"state": "!null"}}, where, "scripted state")
    scanned = (f"<strong>{dist}</strong> distinct pages ({urls} URLs, including filter, sort and search variants)"
               if distinct is not None and distinct < npages else f"<strong>{urls}</strong> pages")
    bits = [f"{scanned} scanned with axe-core"
            + (f": {urls} of {disc_t} discovered URLs" if disc is not None and disc != npages else ": every discovered URL"),
            f"<strong>{templates}</strong> templates tested in {_browsers(cov['browsers']) or 'no browser'} "
            f"through {rep_pages}" + (f" and {states_t}" if cov.get("states") else ""),
            (n(crashes, "browser crash") if crashes is not None else "browser crashes not recorded")
            + "".join(f"; {timeout_phrase(t)}" for t in cov.get("timeouts") or [])]
    dsum = report.get("documents")
    if dsum:
        bits.append(documents_line(dsum, L, where))
    elif docs is not None:
        docs_t = L.count("coverage.documents", docs, {"count": "items", "of": "run.documents"}, where)
        bits.append(f"<strong>{docs_t}</strong> documents (PDF and other files) not assessed")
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
        <li>{mark("not_compliant")}<strong>{sc("not_compliant")}</strong> confirmed failing</li>
        <li>{mark("proposed")}<strong>{sc("proposed_fail")}</strong> proposed fail</li>
        <li>{mark("proposed")}<strong>{sc("proposed_pass")}</strong> proposed pass</li>
        <li>{mark("proposed")}<strong>{sc("proposed_not_applicable")}</strong> proposed not applicable</li>
        <li>{mark("needs_manual_check")}<strong>{sc("needs_manual_check")}</strong> unassessed</li>
        <li>{mark("compliant")}<strong>{sc("compliant")}</strong> compliant</li>
        <li>{mark("not_applicable")}<strong>{sc("not_applicable")}</strong> not applicable</li>
      </ul>
      <p class="verdict__rule">To conform, all 50 criteria must be compliant or not applicable. Only confirmed evidence fails a criterion: an axe violation, text below the contrast threshold in the rendered pixels, or a person's review. A browser-check failure or a reviewer's reading of the evidence is proposed and counts only after a person confirms it. 4.1.1 Parsing is met by definition under the 2023 errata to WCAG 2.1.</p>
    </section>
""")
    out.append(barriers(causes, counts, anchor, ledger=L))

    out.append('    <section aria-labelledby="board-h">\n      <h2 class="section" id="board-h">All 50 criteria at a glance</h2>\n'
               + ('      <p class="muted">The board covers the web pages. Documents do not change it; they are reported under '
                  '<a href="#docs-h">Documents</a> and listed as leads under the criteria they fail.</p>\n' if report.get("documents") else "")
               + '      <div class="board">\n')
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
                    label = f'proposed {LABEL_VERDICT[r["proposal"]["proposed"]]}' + (
                        " (automated)" if r["proposal"].get("source") == "automated" else "") + ", awaiting confirmation"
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
    waiting = sum(c.get("provisional", False) for c in fixable)
    advice = sum(bool(c.get("best_practice")) for c in fixable)
    aside = report.get("suppressed_causes") or []
    cause_claim = lambda cid, value, where: L.count(  # noqa: E731
        f"causes.{cid}", value, {"count": "items", "of": "root_causes", "where": {**where, "third_party": False}}, "root causes by Jira match")
    new_t = cause_claim("new", sum(c["new"] for c in fixable), {"new": True})
    regress_t = cause_claim("regression", sum(bool(c.get("regression_of")) for c in fixable), {"regression_of": "!empty"})
    unrated_key = ('<div><dt><span class="meter" aria-hidden="true">' + '<i class=""></i>' * 4 +
                   '</span>Unrated</dt><dd>Found by a browser check or a review; rated once a person confirms it</dd></div></dl>')
    out.append(f"""    <section aria-labelledby="dev-h">
      <h2 class="section" id="dev-h">For developers: fix</h2>
      <p class="lede">{n(len(fixable) - waiting - advice, "confirmed WCAG root cause")}, {waiting} awaiting confirmation{f", and {n(advice, 'advice item')} from axe best-practice rules, which are not WCAG failures" if advice else ""}. Each is one defect, however many pages repeat it. {new_t} have no Jira issue yet and carry a <span class="tag tag--new">New</span> badge{f", and {regress_t} may be a regression of a closed issue" if regress_t != "0" else ""}.{f" {n(len(aside), 'reported cause')} set aside as false positives are listed with their reasons in report.json." if aside else ""}</p>
      {sevkey[0].replace("</dl>", unrated_key) if sevkey else ""}
      <p class="muted">An axe finding's rating is axe-core's impact level for that kind of defect, not a test of the affected feature; each entry says what was observed.</p>
""")
    if not fixable:
        out.append("      <p>No root causes found.</p>\n")
    for sev in C.SEVERITY_ORDER:
        grp = [c for c in fixable if c["severity"] == sev]
        if not grp:
            continue
        out.append(f'      <h3 class="sevhead">{meter(sev)}{SEV_LABEL.get(sev, sev)} <span class="sevhead__n">{n(len(grp), "root cause")}</span></h3>\n      <ol class="items">')
        for c in grp:
            key = ("".join(f'<a class="jira" href="{E(JIRA + k)}">{E(k)}</a>' for k in c["jira"]) if c["jira"] else
                   f'<span class="tag tag--regression">Regression of {E(", ".join(c["regression_of"]))}?</span>'
                   if c.get("regression_of") else '<span class="tag tag--new">New</span>')
            crit = ", ".join(f'<a href="{anchor(x)}">{x}</a>' for x in c["criteria"]) or "best practice"
            if c.get("best_practice"):
                crit = "advice" + (f", related to {crit}" if c["criteria"] else "")
            reach = reach_of(c, L)
            how = SOURCE[c["source"]] + (f" in {_browsers(c['browsers'])}" if c.get("browsers") else "")
            if c.get("states"):
                how += f" (states: {', '.join(c['states'])})"
            example = f' <span class="muted">For example {E(c["pages"][0])}</span>' if c["pages"] else ""
            flag = f'<p class="flag">{E(c["label"])}</p>' if c.get("label") else ""
            if c.get("regression_of"):
                was = ", ".join(f'<a class="jira" href="{E(JIRA + k)}">{E(k)}</a>' for k in c["regression_of"])
                flag += (f'<p class="flag">Possible regression: {was} {"is" if len(c["regression_of"]) == 1 else "are"} closed '
                         f'and may describe this defect. A person confirms it still fails before reopening or filing.</p>')
            rating = "Unrated until a person confirms it" if sev == C.UNRATED else f"{sev} severity"
            evid = f" Evidence: {links(c['evidence'])}." if c.get("evidence") else ""
            what = c["title"] if c["source"] != "review" else f"Element: {c['title']}"
            why = (f'<p>Cause: {E(c["note"]["note"].rstrip("."))}. <span class="muted">Noted by '
                   f'{E(c["note"].get("reviewer") or "a reviewer")}.</span></p>') if c.get("note") else ""
            out.append(f"""
        <li class="item">
          <p class="item__key">{key}<span class="item__crit">{crit}</span></p>
          <div class="item__body">
            {flag}<h4>{E(c["consequence"].rstrip("."))}.</h4>
            <p>{E(what)}.{example}</p>
            {why}<p class="muted">Affects {reach}. Found by {E(how)}. {rating}.{evid}</p>
            <p class="muted">Confidence: {E(c["confidence"])} ({E(c["confidence_reason"])}).</p>
          </div>
        </li>""")
        out.append("</ol>\n")
    if third:
        out.append(f'      <p class="muted">{n(len(third), "further root cause")} sit inside third-party widgets; report.json lists them.</p>\n')
    if aside:
        # Set-aside causes stay visible with who set them aside, so a model's classification never
        # silently removes evidence.
        lis = "".join(f"<li>{E(a['title'])} ({E(', '.join(a.get('criteria') or []))}): {E(a['reason'])} "
                      f"<span class=\"muted\">Set aside by {E(a['by'])}"
                      + ("; not confirmed by a person" if "model" in str(a["by"]).lower() else "") + ".</span></li>"
                      for a in aside)
        out.append(f'      <h3 class="subhead">Set aside as false positives</h3>\n      <ul>{lis}</ul>\n')
    if gone := report.get("not_reproduced"):
        # Failures a fresh, settled page did not repeat stay visible with their evidence, as leads.
        def shots(x):
            files = [a[k] for v in x["by_browser"].values() for a in v["attempts"][:1] for k in ("before", "after") if a.get(k)]
            return f" Evidence: {links(['checks/' + f for f in files])}." if files else ""
        lis = "".join(f"<li>{E(x['title'])} ({E(', '.join(x['criteria']))}): {E(x['check'])} failed on the first pass in "
                      f"{E(_browsers(x['browsers']))} and passed when run again on a fresh, settled page."
                      f"{shots(x)} <a href=\"checks/{E(x['path'])}\">repro.json</a></li>" for x in gone)
        out.append(f'      <h3 class="subhead">Did not reproduce</h3>\n      <p class="muted">Kept as leads, not root causes. '
                   f'A person can still check them by hand.</p>\n      <ul>{lis}</ul>\n')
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
            <p><strong>Proposed {LABEL_VERDICT[pr["proposed"]]}</strong>{" (automated, awaiting confirmation)" if pr.get("source") == "automated" else f", {pr['confidence']} confidence"}. {E(pr["rationale"])}{evid}</p>
            {boxes(_steps(r["manual_steps"]), f"Steps to confirm {r['id']}")}
          </div>
        </li>""")
        out.append("\n      </ol>\n")
    if todo:
        out.append('      <h3 class="subhead">No verdict yet</h3>\n      <ol class="items items--check">')
        for r in todo:
            lead = f'<p class="muted">{E("; ".join(r["leads"]).rstrip("."))}.</p>' if r["leads"] else ""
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
    out.append(thead.replace(">Tickets<", ">Known Jira issues<"))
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
                label = f'Proposed: {LABEL_VERDICT[r["proposal"]["proposed"]]}' + (
                    " (automated)" if r["proposal"].get("source") == "automated" else "")
            ref, key = f"criteria[id={r['id']}]", f"crit.{r['id']}"

            def cell(field, how, of, word=None):
                return L.count(f"{key}.{field}", r[f"{field}_affected"], {"count": how, "of": f"{ref}.{of}"},
                               "criteria table", word)
            pages = f'{cell("pages", "distinct_pages", "affected_pages")} of {dist if distinct else urls}' if r.get("pages_affected") else DASH
            if r.get("variants_affected"):
                pages += f' + {cell("variants", "variants", "affected_pages", "variant")}'
            if r.get("states_affected"):
                pages += f' + {cell("states", "distinct", "affected_states", "state")}'
            if r.get("severity"):
                sev = f'{meter(r["severity"])}{r["severity"]}'
            elif r["status"] == "proposed" and r["proposal"]["proposed"] == "fail":
                sev = '<span class="muted">Unrated until confirmed</span>'
            else:
                sev = DASH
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
          <td>{E(r["evidence"])}{doc_lead(r, L)}{transcript_links(r)}</td>
          <td class="num">{pages}</td>
          <td class="sev">{sev}</td>
          <td>{tks}</td>
        </tr>""")
        out.append("</tbody>\n")
    out.append("        </table>\n      </div>\n    </section>\n\n")

    if report.get("documents"):
        out.append(documents_section(report["documents"], anchor, meter, L))
    not_sampled = cov["templates_not_sampled"]
    every = cov["axe_ran_on"] == npages
    axe_every = L.add("coverage.axe_on_every_url", every, {"all": "axe_ran"}, "method", "universal",
                      "every one" if every else f'{cov["axe_ran_on"]} of the URLs')
    states = f", plus {n(cov['states'], 'scripted state')} such as opened and applied filters" if cov.get("states") else ""
    skipped = f" {n(len(not_sampled), 'smaller template')} were not tested in the browser." if not_sampled else ""
    engine = ((report.get("meta") or {}).get("checks") or {}).get("motionEngine")
    motion_note = (f" Motion, flash and self-navigation were measured in {E(_browsers([engine]))} only, because those readings"
                   " do not depend on the browser engine." if engine else "")
    out.append(f"""    <section aria-labelledby="method-h">
      <h2 class="section" id="method-h">Method and scope</h2>
      <dl class="facts">
        <div><dt>Site tested</dt><dd>{E(report.get("baseline") or "")}. No public host was contacted.</dd></div>
        <div><dt>Crawl</dt><dd>Screaming Frog SEO Spider {E(str(m.get("sf_version", "?")))} rendered {E(crawl_phrase(npages, cov.get("distinct_pages_crawled")))} with JavaScript and ran axe-core on {E(axe_every)}. External links were not crawled.</dd></div>
        <div><dt>Browser checks</dt><dd>Playwright keyboard, focus, zoom, reflow, text-spacing, hover, orientation, shortcut and pixel-contrast checks, with screenshots and crops, in {E(_browsers(cov["browsers"]) or "no browser")}. They ran on {rep_pages} from {templates} {"template" if cov["templates_sampled"] == 1 else "templates"}: one typical page per template, and for templates of more than 50 pages also the page with the most words{states}.{skipped} {n(crashes or 0, "browser crash")} recorded.{motion_note} No screen reader was run; Playwright's ARIA snapshot, computed from the page's markup, stands in for one.</dd></div>
        <div><dt>Confirmed and proposed</dt><dd>Confirmed evidence fails a criterion: an axe violation not set aside as a false positive, text below the contrast threshold in the rendered pixels, an open recorded finding, or a person's review. A browser-check failure on its own proposes a fail that a person confirms or overrides in manual.json. Missing Space on a control that Enter operates is a note, not a keyboard failure.</dd></div>
        <div><dt>Review step</dt><dd>Each criterion the evidence could not decide went to a review packet: the criterion's intent, a decision rule, the screenshots and crops, the leads and the known Jira issues. The reviewer proposed a verdict, a confidence and the steps to confirm it. A proposal never makes a criterion compliant; a person confirms or overrides it.</dd></div>
        <div><dt>Judgment cost</dt><dd>{E(usage_line(report.get("judgment_usage")))}</dd></div>
        <div><dt>Not applicable</dt><dd>{"Decided from a full-crawl inventory of media, forms and inputs, or by a recorded review." if cov["inventory_available"] else "No inventory columns in the crawl, so nothing was marked not applicable automatically."}</dd></div>
        <div><dt>Severity</dt><dd>Velir scale from axe-core impact: critical is Critical, serious is High, moderate and minor are Medium, best practice is Low. Pixel-contrast text below 3:1 is High; from 3:1 up to the 4.5:1 (or large-text 3:1) threshold it is Medium. Browser-check and review findings are unrated until a person confirms them.</dd></div>
        <div><dt>Out of scope</dt><dd>WCAG 2.2 and AAA results{f" ({n(cov['out_of_scope_rules'], 'axe rule')})" if cov.get("out_of_scope_rules") else ""}{". Documents get an automated structural check (see Documents), not a full PDF/UA audit" if report.get("documents") else ", and the documents in the coverage line"}.</dd></div>
        <div><dt>Pages tested in the browser</dt><dd><ul class="pages">{"".join(f"<li>{E(r['template'])}: {E(r['path'])} ({r['count']})</li>" for r in reps)}</ul></dd></div>
      </dl>
""")
    if val:
        ps = val["precision_sample"]
        if ps["size"]:
            who = ps.get("classified_by") or []
            label = ("A model classified" if who == ["model"] else "A person classified" if "model" not in who and "unrecorded" not in who
                     else "A reviewer classified")
            mix = ", ".join(f"{k} {SOURCE_SHORT.get(s, 'other')}" for s, k in sorted((ps.get("by_source") or {}).items(), key=lambda x: -x[1]))
            items = "validation.precision_sample.items"

            def pc(key, value, word=None, verdict=None, who_is=None):
                where = {**({"verdict": verdict} if verdict else {}), **({"classified_by": who_is} if who_is else {})}
                src = {"count": "items", "of": items, **({"where": where} if where else {})}
                return L.count(f"precision.{key}", value, src, "known issues", word)
            by = ps.get("by_classifier") or {}
            if by.get("person") and by.get("model"):
                label = (f"A person ({pc('person', by['person'], who_is={'not_in': NOT_PERSON})}) and a model "
                         f"({pc('model', by['model'], who_is='model')}) classified")
            prec = (f"{label} a sample of {pc('size', ps['size'], 'reported root cause')}" + (f", stratified by source ({mix})" if mix else "")
                    + f": {pc('true_positive', ps['true_positive'], verdict='true_positive')} real defects, "
                    + f"{pc('false_positive', ps['false_positive'], verdict='false_positive')} false positives"
                    + (f" and {pc('uncertain', ps['uncertain'], verdict='uncertain')} uncertain" if ps["uncertain"] else "")
                    + ("; not confirmed by a person" if who == ["model"] else "")
                    + ("; the model's classifications are not confirmed by a person" if by.get("person") and by.get("model") else "") + "."
                    + "".join(f" {k} of the {ps['size']} classifications carry over unchanged from run {r}."
                              for r, k in (ps.get("carried_from") or {}).items())
                    + " False positives are set aside above.")
        else:
            prec = "No precision sample was recorded."
        where = "known issues"

        def jira(key, value, of, filt):
            return L.count(f"jira.{key}", value, {"count": "items", "of": of, "where": filt}, where, kind="jira")
        found_t = jira("found", val["found"], "validation.issues", {"found": True})
        known_t = jira("known", val["known"], "run.open_jira", {})
        scoped = (f" Counting only the {jira('known_with_criteria', val['known_with_criteria'], 'run.open_jira', {'criteria': '!empty'})} that name a criterion, it matched "
                  f"{jira('found_with_criteria', val['found_with_criteria'], 'validation.issues', {'found': True, 'criteria': '!empty'})}." if val["known_with_criteria"] != val["known"] else "")
        table = "".join(
            f'<tr class="tr-c"><th scope="row" class="num"><a href="{anchor(cid)}">{cid}</a></th>'
            f'<td class="num">{jira(f"{cid}.known", v["known"], "validation.issues", {"criteria": {"has": cid}})}</td>'
            f'<td class="num">{jira(f"{cid}.found", v["found"], "validation.issues", {"found_criteria": {"has": cid}})}</td><td class="num">{v["missed"]}</td><td class="num">{v["new"]}</td>'
            f'<td class="st"><span class="st__in">{mark(v["status"])}<span>{STATUS[v["status"]][1]}</span></span></td></tr>'
            for cid, v in val["per_criterion"].items())
        missed = ", ".join(i["key"] for i in val["issues"] if not i["found"]) or "none"
        found_sum = sum(v["found"] for v in val["per_criterion"].values())
        found_note = (f"An issue counts as found under a criterion only when the evidence that matched it supports "
                      f"that criterion, so an issue matched overall can still be missed under another criterion it "
                      f"names. Matches through axe advice (best-practice) rules count as found. "
                      + (f"One issue can name several criteria, so the Found column sums to "
                         f"{L.count('jira.found_sum', found_sum, {'count': 'sum_len', 'of': 'validation.issues', 'key': 'found_criteria'}, where, kind='jira')} "
                         f"against {L.count('jira.found_issues', val['found'], {'count': 'items', 'of': 'validation.issues', 'where': {'found': True}}, where, 'issue', kind='jira')} matched. "
                         if found_sum != val["found"] else ""))
        out.append(f"""      <h3 class="subhead" id="validation-h">Checked against known issues</h3>
      <p>This run matched {found_t} of {known_t} open Jira accessibility issues.{scoped} The issues decided no criterion, but the reviewers who proposed verdicts could see them, so this is a match count, not the recall of an independent test. {E(prec)} Of the {new_t} root causes with a New badge above, which match no Jira issue, open or closed, {len(val["new_findings"])} are rated Medium or higher.</p>
      <div class="tablewrap" role="region" aria-label="Known issues by criterion, scrollable" tabindex="0">
        <table class="criteria vt">
          <caption>Known issues found and missed, and new root causes, by criterion</caption>
          <thead><tr><th scope="col" class="num">ID</th><th scope="col" class="num">Known</th><th scope="col" class="num">Found</th><th scope="col" class="num">Missed</th><th scope="col" class="num">New</th><th scope="col">Status here</th></tr></thead>
          <tbody>{table}</tbody>
        </table>
      </div>
      <p class="muted">{E(found_note)}Missed: {E(missed)}.</p>
""")
    out.append("    </section>\n\n")
    out.append(tail)
    report["claims"] = L.claims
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
    # Assessments that failed for a reason other than a crash, by browser, and whether the same page
    # and state completed in the other browsers.
    done = {(c.get("page"), c.get("state"), c.get("browser")) for c in checks_meta.get("coverage", []) or []
            if c.get("evidence") == "captured"}
    failed = defaultdict(list)
    for c in checks_meta.get("coverage", []) or []:
        if c.get("evidence") != "captured" and "timeout" in str(c.get("evidence")).lower():
            failed[c.get("browser")].append((c.get("page"), c.get("state")))
    browsers = {c.get("browser") for c in checks_meta.get("coverage", []) or []}
    timeouts = [{"browser": b, "count": len(items), "items": [{"page": p, "state": st} for p, st in items],
                 "completed_in": sorted(o for o in browsers - {b} if all((p, st, o) in done for p, st in items))}
                for b, items in sorted(failed.items())]
    return {"pages_discovered": meta.get("discovered_pages"), "documents_not_assessed": meta.get("documents"),
            "timeouts": timeouts,
            "states": states, "crashes": None if crashes is None else sum(c.get("result") != "retry" for c in crashes),
            "crash_retries": None if crashes is None else sum(c.get("result") == "retry" for c in crashes),
            "out_of_scope_rules": len(out_of_scope)}


# Flag name, argparse destination, for the reducer inputs a run records in run.json.
RUN_PATHS = ("frog", "pages", "checks", "meta", "findings", "manual", "crawl_list", "jira_links")
RUN_VALUES = RUN_PATHS + ("site", "baseline", "run_date", "pdf")


def parser():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--run", help="a run folder: read its run.json (or assess-args.json), add judgment/proposals.json "
                    "and precision.json when present, and keep the recorded run date; other flags override")
    ap.add_argument("--frog")
    ap.add_argument("--pages")
    ap.add_argument("--checks", help="folder holding checks.json, contrast.json and run-meta.json")
    ap.add_argument("--out")
    ap.add_argument("--site")
    ap.add_argument("--findings")
    ap.add_argument("--manual")
    ap.add_argument("--jira-links", help="jira-links.json: [{cause, key, relation: same|not_same, by, date}] a person "
                    "recorded; overrides the matching heuristics (with --run, default <run>/inputs/jira-links.json)")
    ap.add_argument("--proposals", help="judgment/proposals.json written by the review step")
    ap.add_argument("--precision", help="judgment/precision.json: sampled root causes classified by a reviewer")
    ap.add_argument("--crawl-list", help="limit the crawl exports to these URLs, as the runner did")
    ap.add_argument("--baseline")
    ap.add_argument("--meta", help="JSON with sf_version, crawl_db_id, commit, ...")
    ap.add_argument("--run-date", help="default today, except with --run, which keeps the run's own date")
    ap.add_argument("--pdf", action="store_true", default=None,
                    help="also print report.pdf (needs the browser checks' node_modules)")
    ap.add_argument("--template", default=str(Path(__file__).resolve().parent.parent / "template" / "accessibility-report.html"))
    return ap


def run_inputs(run):
    """The reducer inputs a run recorded: run.json, or assess-args.json for runs made before it existed.
    Paths inside the run's recorded folder follow the run folder, so a copy re-renders from itself."""
    run = Path(run).resolve()
    doc = load_json(run / "run.json", None)
    if doc is not None:
        vals = {k: doc.get(k) for k in RUN_VALUES}
        old = run
    else:
        args = load_json(run / "assess-args.json", None)
        if args is None:
            sys.exit(f"assess: {run} has no run.json or assess-args.json; run run_assessment.py first")
        ns = parser().parse_args(args)
        vals = {k: getattr(ns, k) for k in RUN_VALUES}
        old = Path(ns.out).resolve() if ns.out else run
    for k in RUN_PATHS:
        if vals[k]:
            p = Path(vals[k])
            if not p.is_absolute():
                p = run / p
            else:
                try:
                    p = run / p.relative_to(old)
                except ValueError:
                    pass
            vals[k] = str(p)
    if not vals["run_date"]:
        vals["run_date"] = (load_json(run / "report.json", {}) or {}).get("run_date")
    return vals


def run_data(frog, check_rows, manual, findings, crawl_list, meta_path, out=None):
    """The run's own data that claims are checked against, read apart from the reducer's results."""
    dismissed = manual.get("dismissals", [])
    docs = Path(meta_path).parent / "discovery" / "documents.json" if meta_path else None
    docs = load_json(docs, None) if docs else None
    return {"urls": list(frog["pages"]), "axe_ran": list(frog["axe_ran"]), "crawl_list": crawl_list,
            "violations": frog["violations"],
            "check_rows": [r for r in check_rows if not (r.get("result") == "fail" and is_dismissed(r, dismissed))],
            "open_jira": [f for f in findings if f.get("source") == "jira" and is_open(f)],
            "documents": list(docs) if isinstance(docs, (list, dict)) else None,
            "document_results": (load_json(Path(out) / "documents.json", {}) or {}).get("results") if out else None}


def valid_usage(u):
    """Problems with judgment/usage.json: the model's id and effort, tokens, wall seconds and who classified."""
    if not isinstance(u, dict):
        return ["usage.json must be an object"]
    bad = [f"{k} must be a non-empty string" for k in ("model", "effort", "classified_by")
           if not isinstance(u.get(k), str) or not u[k].strip()]
    bad += [f"{k} must be a number of 0 or more" for k, kind in
            (("input_tokens", int), ("output_tokens", int), ("wall_seconds", (int, float)))
            if isinstance(u.get(k), bool) or not isinstance(u.get(k), kind) or u[k] < 0]
    return bad


def usage_line(u):
    """'Judgment: <model> (<effort>), N tokens, M minutes.' or 'Judgment: not recorded.'"""
    if not u or valid_usage(u):
        return "Judgment: not recorded."
    minutes = f"{u['wall_seconds'] / 60:.1f}".removesuffix(".0")
    return (f"Judgment: {u['model']} ({u['effort']}), {u['input_tokens'] + u['output_tokens']:,} tokens, "
            f"{minutes} {'minute' if minutes == '1' else 'minutes'}.")


def main(argv=None, *, frog=None, timing=None):
    ap = parser()
    a = ap.parse_args(argv)
    if a.run:
        run = Path(a.run).expanduser().resolve()
        for k, v in run_inputs(run).items():
            if getattr(a, k) is None:
                setattr(a, k, v)
        a.out = a.out or str(run)
        for k, name in (("proposals", "proposals.json"), ("precision", "precision.json")):
            if getattr(a, k) is None and (run / "judgment" / name).is_file():
                setattr(a, k, str(run / "judgment" / name))
        if a.manual is None and (run / "inputs" / "manual.json").is_file():
            a.manual = str(run / "inputs" / "manual.json")
        if a.jira_links is None and (run / "inputs" / "jira-links.json").is_file():
            a.jira_links = str(run / "inputs" / "jira-links.json")
        if not a.run_date:
            sys.exit(f"assess: {run} records no run date; pass --run-date")
    a.run_date = a.run_date or date.today().isoformat()
    for k in ("frog", "pages", "checks", "out", "site"):
        if not getattr(a, k):
            ap.error(f"--{k} is required (or --run with a recorded {k})")
    a.baseline = a.baseline or ""
    if a.jira_links and not Path(a.jira_links).is_file():
        sys.exit(f"assess: --jira-links {a.jira_links} is not a file")

    listed = ([u.strip() for u in Path(a.crawl_list).read_text().splitlines() if u.strip()]
              if a.crawl_list else None)
    if frog is None:
        try:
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
    meta = load_json(a.meta, {})
    extras = coverage_extras(frog, meta, checks_meta)
    check_rows = load_json(checks_dir / "checks.json", [])
    # Causes the reproduction step could not repeat become leads: their failing rows read as inconclusive.
    import repro as R
    repro_doc = load_json(checks_dir / "repro" / "repro.json", None)
    check_rows, contrast, gone = R.demote(check_rows, contrast, repro_doc)
    proposals = [{**p, "rationale": run_counts(p["rationale"], check_rows, extras["timeouts"])}
                 if isinstance(p.get("rationale"), str) else p for p in load_json(a.proposals, [])]
    report = reduce(frog, load_json(a.pages, {}), check_rows,
                    load_json(a.findings, []), load_json(a.manual, {}), contrast=contrast,
                    proposals=proposals, folders=folders, precision=load_json(a.precision, []),
                    jira_links=load_json(a.jira_links, []) if a.jira_links else None,
                    repro=repro_doc, bench=load_json(BENCHMARK_PRECISION, None), not_reproduced=gone)
    report["coverage"].update(extras)
    if repro_doc:
        report["coverage"]["repro"] = {"seconds": repro_doc.get("seconds"), "targets": repro_doc.get("targets"),
                                       "causes": len(repro_doc.get("causes", [])), "settle": repro_doc.get("settle")}
    transcript.attach(report, checks_dir, out)
    documents.attach(report, load_json(out / "documents.json", None))
    usage = load_json(out / "judgment" / "usage.json", None)
    report.update(site=a.site, run_date=a.run_date, baseline=a.baseline,
                  judgment_usage=None if valid_usage(usage) else usage, meta={**meta, "checks": {
                      k: checks_meta.get(k) for k in ("playwright", "browsers", "motionEngine", "startedAt", "endedAt", "crashes")}})
    page = render(report, Path(a.template).read_text())
    if bad := claims.verify(report, run_data(frog, check_rows, load_json(a.manual, {}), load_json(a.findings, []),
                                             listed, a.meta, out)):
        for b in bad:
            print(f"claim: {b}", file=sys.stderr)
        sys.exit(f"assess: {n(len(bad), 'claim')} in the report do not match the run data; nothing was written")
    (out / "report.json").write_text(json.dumps(report, indent=1))
    (out / "report.html").write_text(page)
    (out / "manual-worksheet.md").write_text(worksheet(report))
    guide.write(report, out, check_rows, load_json(a.precision, []))
    jira_draft.write(report, load_json(a.findings, []), out)
    if a.pdf:
        started = time.monotonic()
        pdf_report(out)
        if timing is not None:
            timing["pdf"] = round(time.monotonic() - started, 1)
    s, c = report["score"], report["summary"]
    rc = [x for x in report["root_causes"] if not x.get("third_party")]
    advice = sum(bool(x.get("best_practice")) for x in rc)
    waiting = sum(bool(x.get("provisional")) for x in rc)
    print(f"{s['verdict']}: {c['not_compliant']} confirmed failing, {c['proposed_fail']} proposed fail, "
          f"{c['proposed_pass']} proposed pass, {c['proposed_not_applicable']} proposed not applicable, "
          f"{c['compliant']} compliant, {c['not_applicable']} not applicable, {c['needs_manual_check']} unassessed; "
          f"{len(report['root_causes'])} root causes: {len(rc) - waiting - advice} confirmed WCAG, {waiting} awaiting "
          f"confirmation, {advice} advice ({len(report['suppressed_causes'])} set aside) -> {out / 'report.html'}")
    if v := report.get("validation"):
        ps = v["precision_sample"]
        print(f"validation: matched {v['found']} of {v['known']} open Jira issues (not independent); "
              f"precision sample: {ps['true_positive']} of {ps['true_positive'] + ps['false_positive']} real "
              f"({ps['uncertain']} uncertain) on {ps['size']} sampled, "
              f"{ps['by_classifier']['person']} by a person and {ps['by_classifier']['model']} by the model; "
              f"{len(v['new_findings'])} new root causes of Medium or higher")
    for c in report.get("suppress_unmatched", []):
        print(f"note: suppress entry {c} matches no root cause in this run", file=sys.stderr)
    for c in report.get("jira_links_unmatched", []):
        print(f"note: jira link {c}", file=sys.stderr)
    for c in report["manual_conflicts"]:
        print(f"conflict: {c}", file=sys.stderr)
    if report["unmapped_axe_rules"]:
        print(f"note: axe rules with no criterion mapping: {', '.join(report['unmapped_axe_rules'])}", file=sys.stderr)


if __name__ == "__main__":
    main()
