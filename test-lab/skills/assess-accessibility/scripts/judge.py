#!/usr/bin/env python3
"""The judgment step: review packets for undecided criteria, and merging the proposals.

  judge.py prepare <run folder>   writes judgment/<criterion>.md for every criterion the
                                  evidence did not decide, judgment/precision-sample.md, and
                                  judgment/README.md with the proposal format.
  judge.py apply <run folder>     validates judgment/proposals.json (and precision.json if
                                  present) and re-renders the report with them.

A proposal never makes a criterion compliant. It gets its own status, "proposed", until a
person confirms it in manual.json with {"confirms": "<criterion>", "reviewer": ..., "date": ...}
or records their own verdict.
"""
import argparse
import hashlib
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import assess  # noqa: E402
import criteria as C  # noqa: E402

# criterion: (intent, decision rule, evidence.json keys worth reading, crop file prefixes)
GUIDE = {
    "1.1.1": ("Every image, icon and control that carries meaning has a text alternative that serves the same purpose; decorative images are hidden.",
              "Fail when a meaningful image has no alternative, a placeholder or file name, or text that does not match what it conveys. Pass when every image in the sample is correctly described or hidden.",
              ["images"], ["image-"]),
    "1.2.1": ("Prerecorded audio-only and video-only media has a transcript or equivalent.", "Not applicable when no such media exists; otherwise fail without an alternative.", ["images"], []),
    "1.2.2": ("Prerecorded video with sound has captions.", "Not applicable without video; fail when a video lacks captions.", [], []),
    "1.2.3": ("Prerecorded video has audio description or a full text alternative.", "Not applicable without video; fail when neither exists.", [], []),
    "1.2.4": ("Live video with audio has captions.", "Not applicable when the site has no live streams.", [], []),
    "1.2.5": ("Prerecorded video has audio description.", "Not applicable without video; fail when visual information is not described.", [], []),
    "1.3.1": ("Structure shown visually (headings, lists, tables, groups) is also in the markup.", "Fail when a table lacks headers, a visual heading is not a heading, or a list is not marked up as one.", ["headings", "tables", "lists", "landmarks"], []),
    "1.3.2": ("The reading order in the code keeps the meaning of the visual order.", "Fail when the DOM order changes meaning, e.g. a label after its value or columns read out of order. Pass when the main-content order matches the screenshot.", ["mainOrder"], ["page-"]),
    "1.3.3": ("Instructions do not rely only on shape, size, position or sound.", "Fail when an instruction like 'click the green button on the right' has no other cue. Pass when no such instructions exist or each has text.", ["sensoryInstructions"], []),
    "1.3.4": ("Content works in portrait and landscape.", "Fail when a page locks orientation.", [], []),
    "1.3.5": ("Fields that collect the user's own data say what they are with autocomplete.", "Fail when a personal-data field lacks the right autocomplete value; not applicable without such fields.", ["forms"], []),
    "1.4.1": ("Colour is not the only way to show information, state or a link.", "Fail when a link in text, a state or an error differs from its surroundings only by colour.", ["links"], ["page-"]),
    "1.4.2": ("Audio that plays automatically for more than 3 seconds can be paused or muted.", "Not applicable when nothing plays sound automatically.", ["animations"], []),
    "1.4.3": ("Text has at least 4.5:1 contrast (3:1 for large text).", "Fail on any measured text below threshold.", [], ["text-"]),
    "1.4.4": ("Text can be resized to 200% without loss of content or function.", "Fail when zoomed text is clipped, overlaps or disappears.", [], ["page-"]),
    "1.4.5": ("Text is real text rather than an image of text, unless essential.", "Fail when an image carries text that could be real text (a logo is exempt).", ["images"], ["image-"]),
    "1.4.10": ("At 320 CSS pixels wide content reflows without two-dimensional scrolling.", "Fail on horizontal page scroll at 320 px outside tables, maps and diagrams.", [], ["page-320"]),
    "1.4.11": ("Focus indicators, control boundaries and meaningful graphics have 3:1 contrast against adjacent colours.", "Fail when an indicator or the boundary needed to find a control is below 3:1. A border that is not needed to identify the control does not fail.", [], ["focus-", "control-"]),
    "1.4.12": ("Content survives wider letter, word, line and paragraph spacing.", "Fail when text is clipped with the WCAG spacing applied.", [], []),
    "1.4.13": ("Content shown on hover or focus can be dismissed, can be hovered and stays until dismissed.", "Fail when a tooltip or menu that appears on hover or focus cannot be dismissed with Escape, disappears when the pointer moves onto it, or vanishes on its own.", ["hoverFocus"], ["popup-"]),
    "2.1.1": ("Everything works with a keyboard.", "Fail when any control cannot be operated with the keyboard.", [], []),
    "2.1.2": ("Keyboard focus never gets trapped.", "Fail when Tab or Shift+Tab cannot leave a component.", [], []),
    "2.1.4": ("Single-character shortcuts can be turned off or remapped.", "Not applicable when no single-key shortcuts exist.", [], []),
    "2.2.1": ("Time limits can be turned off, adjusted or extended.", "Fail when content times out or auto-advances with no control; pass or not applicable when no time limits exist.", ["refresh", "timers"], []),
    "2.2.2": ("Moving, blinking, scrolling or auto-updating content can be paused, stopped or hidden.", "Fail when a carousel or animation that starts automatically and lasts more than 5 seconds has no pause, stop or hide control.", ["carousels", "pauseControls", "animations", "timers"], ["page-"]),
    "2.3.1": ("Nothing flashes more than three times a second.", "Pass when no flashing content is found; fail on any flash above threshold.", ["animations"], []),
    "2.4.1": ("A skip link or landmarks let keyboard users bypass repeated blocks.", "Pass when a working skip link or a main landmark exists on every template.", ["landmarks", "links"], []),
    "2.4.2": ("Each page has a title that describes its topic or purpose.", "Fail when titles are missing, generic or duplicated across different pages; pass when each sampled title names the page and site.", ["title", "h1"], []),
    "2.4.3": ("Focus order preserves meaning and operability.", "Fail when focus jumps to hidden or out-of-order elements, or leaves an open dialog.", [], []),
    "2.4.4": ("Each link's purpose is clear from its text or context.", "Fail when a link has no name, or names like 'Learn more' cannot be told apart even in context.", ["links"], []),
    "2.4.5": ("Pages can be found more than one way (navigation, search, site map, related links).", "Pass when at least two ways exist across the sampled pages; fail when a page is reachable one way only.", ["search", "sitemap", "navigation"], []),
    "2.4.6": ("Headings and labels describe their topic or purpose.", "Fail when a heading or label is empty, generic or misleading.", ["headings", "forms"], []),
    "2.4.7": ("Keyboard focus is visible.", "Fail when a focusable element shows no visible change on focus.", [], ["focus-"]),
    "2.5.1": ("Multipoint or path gestures have a single-pointer alternative.", "Not applicable when nothing needs a pinch, swipe or drag; fail when a gesture-only feature exists.", ["carousels"], []),
    "2.5.2": ("Pointer actions fire on release or can be aborted.", "Fail when a down-event triggers an action that cannot be undone.", [], []),
    "2.5.3": ("A control's accessible name contains its visible label.", "Fail when a visible label is missing from the accessible name.", [], []),
    "2.5.4": ("Motion-triggered features have a control alternative and can be disabled.", "Not applicable when nothing responds to device motion.", [], []),
    "3.1.1": ("The page language is declared.", "Pass when every page declares a valid lang.", [], []),
    "3.1.2": ("Passages in another language are marked with lang.", "Fail when a passage in another language lacks a lang attribute; pass when none exist or all are marked.", ["mainOrder"], []),
    "3.2.1": ("Focusing an element does not change context.", "Fail when focus alone opens a new view, submits or moves focus elsewhere.", [], []),
    "3.2.2": ("Changing a control does not change context without warning.", "Fail when selecting an option navigates or reloads without the user expecting it.", ["forms"], []),
    "3.2.3": ("Repeated navigation appears in the same relative order on every page.", "Pass when header and footer navigation keep the same order on every sampled template.", ["navigation"], []),
    "3.2.4": ("Components with the same function are identified consistently.", "Fail when the same component (search, alerts, social links) has different names on different templates.", ["repeatedComponents"], []),
    "3.3.1": ("Input errors are identified and described in text.", "Fail when a form error is shown only by colour or not at all; not applicable without forms that validate.", ["forms", "submitMode"], []),
    "3.3.2": ("Fields have labels or instructions.", "Fail when a field has no visible label or instruction.", ["forms"], []),
    "3.3.3": ("Error messages suggest a correction when one is known.", "Fail when an error gives no suggestion although one is known.", ["forms", "submitMode"], []),
    "3.3.4": ("Legal, financial or data-changing submissions are reversible, checked or confirmed.", "Not applicable when no such forms exist.", ["forms"], []),
    "4.1.1": ("Met by the standard for HTML (2023 errata).", "Always met.", [], []),
    "4.1.2": ("Controls expose a name, role, state and value to assistive technology.", "Fail when a control has no name, the wrong role or a state that contradicts what is shown.", [], []),
    "4.1.3": ("Status messages are announced without moving focus.", "Fail when results, errors or updates appear with no live region or role; pass when each observed update is in a status region.", ["status"], []),
}
assert set(GUIDE) == set(C.IDS)

SCHEMA = {"criterion": "1.4.13", "proposed": "fail | pass | not_applicable | undecided",
          "confidence": "high | medium | low", "rationale": "one or two sentences a client could read",
          "evidence": ["checks/evidence/<template>/<n-s>/<browser>/<file>.png"], "pages": ["/path"],
          "element": "the element at fault, for a fail", "jira": ["MWS-000"],
          "confirm_steps": ["what a person does to confirm it"], "severity": "Critical | High | Medium | Low (fails only)"}


USAGE = {"model": "exact model id, e.g. claude-opus-5-5", "effort": "low | medium | high | ...",
         "input_tokens": 0, "output_tokens": 0, "wall_seconds": 0,
         "classified_by": "model | <person who classified the precision sample>"}


def _load(run):
    report = json.loads((run / "report.json").read_text())
    args = json.loads((run / "assess-args.json").read_text()) if (run / "assess-args.json").is_file() else None
    return report, args


def _arg(args, flag):
    return args[args.index(flag) + 1] if args and flag in args else None


def assessments(run, args):
    """(template, page, state, browser, folder relative to the run) for every captured assessment."""
    checks = Path(_arg(args, "--checks") or run / "checks")
    meta = json.loads((checks / "run-meta.json").read_text()) if (checks / "run-meta.json").is_file() else {}
    out = []
    for c in meta.get("coverage", []):
        if c.get("folder") and c.get("evidence") == "captured":
            folder = (checks / c["folder"]).resolve()
            try:
                rel = folder.relative_to(run.resolve())
            except ValueError:
                rel = folder
            out.append({"template": c.get("template"), "page": c.get("page"), "state": c.get("state"),
                        "browser": c.get("browser"), "folder": str(rel), "abs": folder})
    return out, checks


# Crawl-wide inventory columns worth showing for a criterion.
CRAWL_COLUMNS = {
    "1.2.1": ["video", "audio", "media_iframe"], "1.2.2": ["video", "captions", "track", "media_iframe"],
    "1.2.3": ["video", "media_iframe"], "1.2.4": ["video", "media_iframe"], "1.2.5": ["video", "media_iframe"],
    "1.4.2": ["audio", "video", "autoplay"], "2.2.1": ["meta_refresh"], "2.2.2": ["marquee_blink", "autoplay"],
    "1.3.5": ["personal_input", "autocomplete"], "3.3.1": ["form", "input"], "3.3.3": ["form", "input"],
    "3.3.4": ["form", "personal_input"], "3.1.2": ["lang_elements"], "2.1.4": ["accesskey"],
    "2.4.5": ["search", "nav_landmark"],
}


def crawl_facts(cid, frog):
    """Facts from every crawled page: titles for 2.4.2, inventory columns for the rest."""
    if not frog:
        return []
    from urllib.parse import urlsplit
    pages = frog["pages"]
    lines = []
    if cid == "2.4.2":
        titles = defaultdict(set)
        for url, page in pages.items():
            titles[(page.get("title") or "").strip()].add(urlsplit(url).path)
        titles = {t: sorted(ps) for t, ps in titles.items()}
        dup = sorted(((t, ps) for t, ps in titles.items() if len(ps) > 1), key=lambda x: -len(x[1]))
        lines += [f"- {len(pages)} pages, {len(titles)} distinct titles, {sum(1 for p in pages.values() if not (p.get('title') or '').strip())} empty.",
                  f"- {len(dup)} titles shared by different paths (query-string variants of one path are not counted):"]
        lines += [f"  - \"{t}\" on {len(ps)} paths, e.g. {', '.join(ps[:3])}" for t, ps in dup[:15]]
    for col in CRAWL_COLUMNS.get(cid, []):
        hits = sorted(((urlsplit(u).path, p["inventory"].get(col)) for u, p in pages.items()
                       if (p["inventory"].get(col) or 0) > 0), key=lambda x: -x[1])
        lines.append(f"- `{col}` on {len(hits)} of {len(pages)} pages" +
                     (f", e.g. {', '.join(f'{path} ({int(v)})' for path, v in hits[:8])}" if hits else ""))
    return (["## Every crawled page", ""] + lines + [""]) if lines else []


def _digest(value, limit=700):
    text = json.dumps(value, ensure_ascii=False)
    return text if len(text) <= limit else text[:limit] + " …"


def packet(row, guide, report, findings, captured, check_rows, contrast, frog=None):
    cid = row["id"]
    intent, rule, keys, crops = guide
    lines = [f"# {cid} {row['name']} (Level {row['level']})", "",
             f"[Understanding]({row['url'].replace('/TR/WCAG21/#', '/WAI/WCAG21/Understanding/')}.html)", "",
             f"**Intent.** {intent}", "", f"**Decision rule.** {rule}", "",
             f"**Status now.** {assess.STATUS[row['status']][1]}. {row['evidence']}", ""]
    if row["leads"]:
        lines += ["## Leads", ""] + [f"- {x}" for x in row["leads"]] + [""]
    known = [f for f in findings if cid in (f.get("criteria") or []) and assess.is_open(f)]
    lines += ["## Known Jira issues", ""]
    lines += [f"- {f['key']} ({f.get('status')}): {f.get('summary')}; pages {', '.join(f.get('pages') or []) or 'none named'}"
              for f in known] or ["- none"]
    lines.append("")
    rows = [r for r in check_rows if r.get("criterion") == cid]
    if rows:
        tally = Counter((r.get("check"), r.get("result")) for r in rows)
        lines += ["## Browser checks", "", "| Check | Result | Rows |", "| --- | --- | ---: |"]
        lines += [f"| {c} | {res} | {k} |" for (c, res), k in sorted(tally.items())]
        lines.append("")
        examples = [r for r in rows if r.get("result") in ("fail", "inconclusive")][:6]
        if examples:
            lines += ["Examples:", ""] + [f"- {r['result']} {r['check']} on {r['page']} [{r['browser']}"
                                          f"{', ' + r['state'] if r.get('state') else ''}]: {str(r.get('evidence'))[:300]}"
                                          for r in examples] + [""]
    samples = [s for g in (contrast or {}).get("groups", []) for s in g.get("samples", []) if s.get("criterion") == cid]
    if samples:
        lines += ["## Pixel contrast samples", ""]
        by = Counter((s.get("kind", "text"), s.get("result")) for s in samples)
        lines += [f"- {k} {res}: {v}" for (k, res), v in sorted(by.items())]
        worst = sorted([s for s in samples if s.get("result") == "fail"], key=lambda s: s.get("ratio") or 99)[:8]
        lines += [f"- fail {s.get('kind')} {s.get('selector')} '{s.get('text', '')[:40]}' {s.get('ratio', 0):.2f}:1 on "
                  f"{s.get('page')} [{s.get('browser')}]: {', '.join(s.get('crops') or [])}" for s in worst] + [""]
    lines += crawl_facts(cid, frog)
    lines += ["## Captured evidence", "",
              "One folder per page, state and browser. Each has evidence.json (full data), page-1280.png and "
              "page-320.png, and crops. Digests below are Chromium only; read the files for the rest.", ""]
    for a in captured:
        files = sorted(p.name for p in a["abs"].glob("*.png")) if a["abs"].is_dir() else []
        wanted = [f for f in files if any(f.startswith(c) for c in crops)][:12]
        head = f"### {a['template']} {a['page']}{' (' + a['state'] + ')' if a['state'] else ''} [{a['browser']}]"
        lines += [head, "", f"Folder: `{a['folder']}`" + (f"; crops: {', '.join(wanted)}" if wanted else ""), ""]
        if keys and a["browser"] == "chromium" and (a["abs"] / "evidence.json").is_file():
            data = json.loads((a["abs"] / "evidence.json").read_text())
            lines += [f"- `{k}`: {_digest(data.get(k))}" for k in keys] + [""]
    lines += ["## Your proposal", "", "Add one object to judgment/proposals.json:", "", "```json",
              json.dumps({**SCHEMA, "criterion": cid}, indent=2), "```", ""]
    return "\n".join(lines)


SOURCES = ("axe", "contrast", "browser", "review")


def _order(cause):
    return hashlib.sha1(cause["id"].encode()).hexdigest()


def precision_sample(report, size=20):
    """A sample of reported root causes for a reviewer to classify, stratified by source in
    proportion to how many causes each source reported (at least one from each non-empty source),
    and within a source in a fixed pseudo-random order, so wide or known causes are not favoured."""
    causes = [c for c in report.get("root_causes", []) if c["severity"] != "Low" and not c.get("third_party")]
    strata = {src: sorted((c for c in causes if c["source"] == src), key=_order) for src in SOURCES}
    strata = {k: v for k, v in strata.items() if v}
    total = sum(map(len, strata.values()))
    if not total:
        return []
    size = min(size, total)
    quota = {k: max(1, int(size * len(v) / total)) for k, v in strata.items()}
    # Largest remainder for what is left; never more than a stratum holds.
    rest = sorted(strata, key=lambda k: -(size * len(strata[k]) / total - int(size * len(strata[k]) / total)))
    while sum(quota.values()) < size:
        grew = False
        for k in rest:
            if sum(quota.values()) < size and quota[k] < len(strata[k]):
                quota[k] += 1; grew = True
        if not grew:
            break
    while sum(quota.values()) > size:
        k = max(quota, key=lambda k: quota[k])
        quota[k] -= 1
    return [c for k in SOURCES if k in strata for c in strata[k][:quota[k]]]


def awaiting_review(report):
    """Criteria the review step decides: unassessed ones and its own earlier proposals. A
    browser-check failure's proposed fail is confirmed by a person in manual.json instead."""
    return [r for r in report["criteria"] if r["status"] == "needs_manual_check"
            or r["status"] == "proposed" and r["proposal"].get("source") != "automated"]


def prepare(run):
    report, args = _load(run)
    findings = assess.load_json(_arg(args, "--findings"), [])
    captured, checks = assessments(run, args)
    check_rows = assess.load_json(checks / "checks.json", [])
    contrast = assess.load_json(checks / "contrast.json", {})
    frog = None
    if _arg(args, "--frog"):
        listed = (Path(_arg(args, "--crawl-list")).read_text().split() if _arg(args, "--crawl-list") else None)
        frog = assess.frog_inputs.load(_arg(args, "--frog"), page_urls=listed)
    out = run / "judgment"
    out.mkdir(exist_ok=True)
    todo = awaiting_review(report)
    by_principle = defaultdict(list)
    for r in todo:
        (out / f"{r['id']}.md").write_text(packet(r, GUIDE[r["id"]], report, findings, captured, check_rows, contrast, frog))
        by_principle[r["principle"]].append(r["id"])
    sample = precision_sample(report)
    mix = Counter(c["source"] for c in sample)
    lines = ["# Precision sample", "",
             f"{len(sample)} root causes, stratified by source in proportion to the causes reported: "
             + ", ".join(f"{k} {mix[k]}" for k in SOURCES if mix[k]) + ".", "",
             "Classify each root cause from its evidence. Write judgment/precision.json as a list of "
             '{"id", "source", "verdict": "true_positive | false_positive | uncertain", "note", "evidence": [paths], '
             '"classified_by": "model | <person>"}. A false positive is set aside from the report on the next apply.', ""]
    for c in sample:
        shown = c["pages"][:5]
        more = f" and {len(c['pages']) - len(shown)} more" if len(c["pages"]) > len(shown) else ""
        reach = f"{c['pages_affected']} pages" + (f", {c['states_affected']} scripted states" if c.get("states_affected") else "")
        lines += [f"## {c['id']}", "", f"- {c['severity']} {c['source']} {c['rule']}: {c['title']}",
                  f"- {c['consequence']}", f"- affects {reach}; paths: {', '.join(shown)}{more}",
                  f"- Jira: {', '.join(c['jira']) or 'none (new)'}",
                  f"- evidence: {', '.join(c.get('evidence') or []) or 'see the axe exports in frog/'}",
                  f"- sample: {str(c.get('sample', ''))[:300]}", ""]
    (out / "precision-sample.md").write_text("\n".join(lines))
    readme = ["# Judgment", "", f"{len(todo)} criteria need a decision. Packets by principle:", ""]
    readme += [f"- {p}: {', '.join(ids)}" for p, ids in by_principle.items()]
    readme += ["", "Write judgment/proposals.json as a list of objects:", "", "```json", json.dumps([SCHEMA], indent=2), "```", "",
               "Write counts from the browser checks as tokens, so `apply` fills them from this run's data and a",
               "proposal reused in a later run cannot carry stale numbers: `{{rows:<check>:<result>[:<browser>]}}`,",
               "`{{combos:<check>[:<result>]}}` (distinct page-and-state combinations), `{{clean:<check>}}` (combinations",
               "where every reading passed), `{{pages:<check>[:<result>]}}`",
               "and `{{timeouts}}`. Example: \"{{rows:phone-orientation:pass}} orientation checks passed across",
               "{{combos:phone-orientation}} page and state combinations; {{timeouts}}.\"", "",
               "Write a count in a rationale only as a token; `apply` rejects a bare number of 2 or more outside a",
               "token. WCAG numbers (1.4.3), ratios (4.5:1), sizes (320px, 200%), years and quoted text are fine.", "",
               "When you finish, record what the judgment cost in judgment/usage.json, so the report's Method",
               "section can say it: the exact model id, the effort, the tokens the host reported, and the wall time.", "",
               "```json", json.dumps(USAGE, indent=2), "```", "",
               "Then run `judge.py apply <run>`. A proposed fail with high confidence, pages and an element is",
               "listed as a defect labelled 'found by review, awaiting confirmation'.", ""]
    (out / "README.md").write_text("\n".join(readme))
    print(f"{len(todo)} packets and a {len(sample)}-item precision sample -> {out}")
    return todo


# A count in a rationale comes from a token. What is left after tokens, quoted text and the exemptions
# below is a bare number that nothing keeps current.
QUOTED = re.compile(r'"[^"]*"|\u201c[^\u201d]*\u201d')
EXEMPT = re.compile(r"""
    \b\d+(?:\.\d+)+\b                                              # WCAG criterion numbers and versions: 1.4.3, 2.1
  | \b\d+(?:\.\d+)?:\d+\b                                          # contrast ratios: 4.5:1
  | \b\d+(?:\.\d+)?[-\s]?(?:px|pixels?|CSS\s+pixels?|percent)(?!\w)  # sizes: 320px, 320-pixel, 320 CSS pixels
  | \b\d+(?:\.\d+)?%                                              # 200%
  | \b\d+\s?[\u00d7x]\s?\d+\b                                        # viewport sizes: 390x844
  | \b[A-Z][A-Z0-9]+-\d+\b                                          # issue keys: MWS-502
  | \b(?:19|20)\d\d\b(?:-\d\d(?:-\d\d)?)?                           # years and ISO dates
  | \b\d+-[A-Z][a-z]*\b                                             # labels joined to a capital: 24-Hour, not 48-page
""", re.X)
BARE = re.compile(r"(?<![\w.])\d+(?:,\d{3})*(?![\w])")


def bare_numbers(text):
    """Integers of 2 or more in prose that no run-data token supplies and no exemption covers."""
    text = EXEMPT.sub(" ", QUOTED.sub(" ", assess.TOKEN.sub(" ", text or "")))
    return [m[0] for m in BARE.finditer(text) if int(m[0].replace(",", "") or 0) >= 2]


def check_proposals(proposals, run, todo_ids):
    problems = []
    seen = set()
    for i, p in enumerate(proposals):
        where = f"proposal {i + 1} ({p.get('criterion', '?')})"
        if not assess.valid_proposal(p):
            problems.append(f"{where}: needs criterion, proposed, confidence and rationale")
            continue
        if p["criterion"] in seen:
            problems.append(f"{where}: duplicate criterion")
        seen.add(p["criterion"])
        if todo_ids is not None and p["criterion"] not in todo_ids:
            problems.append(f"{where}: the evidence already decided or proposed this criterion; no proposal is needed")
        for path in p.get("evidence") or []:
            if not (run / path).exists():
                problems.append(f"{where}: evidence {path} does not exist in the run folder")
        if p["proposed"] in ("fail", "pass", "not_applicable") and not p.get("confirm_steps"):
            problems.append(f"{where}: confirm_steps are required")
        if bad := assess.token_problems(p["rationale"]):
            problems.append(f"{where}: unknown or malformed run-data token {', '.join(bad)}")
        if bare := bare_numbers(p["rationale"]):
            problems.append(f"{where}: bare number {', '.join(bare)} in the rationale; take a count from a token "
                            "({{rows:...}}, {{combos:...}}, {{clean:...}}, {{pages:...}}, {{timeouts}})")
    return problems


def apply(run):
    report, args = _load(run)
    if not args and not (run / "run.json").is_file():
        sys.exit(f"judge: {run / 'run.json'} is missing; run run_assessment.py first")
    proposals = assess.load_json(run / "judgment" / "proposals.json", None)
    if proposals is None:
        sys.exit(f"judge: no {run / 'judgment' / 'proposals.json'}")
    # A criterion a person has since decided in manual.json keeps its proposal: the review answers it.
    recorded = assess.run_inputs(run).get("manual") if args or (run / "run.json").is_file() else None
    manual = assess.load_json(recorded or run / "inputs" / "manual.json", {})
    reviewed = {rv.get("criterion") or rv.get("confirms") for rv in manual.get("reviews", []) or []}
    todo = {r["id"] for r in awaiting_review(report)} | (reviewed & set(C.IDS))
    if problems := check_proposals(proposals, run, todo):
        sys.exit("judge: proposals rejected:\n  " + "\n  ".join(problems))
    usage = assess.load_json(run / "judgment" / "usage.json", None)
    if usage is None:
        print(f"judge: {run / 'judgment' / 'usage.json'} is missing; the report will say the judgment cost was "
              "not recorded", file=sys.stderr)
    elif problems := assess.valid_usage(usage):
        sys.exit("judge: usage.json rejected:\n  " + "\n  ".join(problems))
    assess.main(["--run", str(run)])


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("action", choices=("prepare", "apply"))
    ap.add_argument("run")
    a = ap.parse_args(argv)
    run = Path(a.run).expanduser().resolve()
    (prepare if a.action == "prepare" else apply)(run)


if __name__ == "__main__":
    main()
