"""Draft Jira issues from a run's root causes: proposed-jira-issues.md.

assess.py writes it beside report.json. It lists the root causes with no open Jira match and never
contacts Jira. A person reproduces each row before filing it.

  A  confirmed failures (axe, measured contrast, or a failure a person confirmed)
  B  awaiting confirmation (browser checks and review proposals)
  C  possible regressions: the cause matches only closed issues
  D  advice from axe best-practice rules, which are not WCAG failures

Reach text comes from the report's claims, so a number here is the number the report prints. The
"[Component]" in a summary is a placeholder taken from the template or page name; rename it.
"""
import re
from pathlib import Path

import claims

PROBLEM = {
    "focus-pixel-difference": "no visible focus change",
    "control-name-role-state": "no accessible name, role or state",
    "form-control-label": "no label or instruction",
    "expanded-state-matches-target": "expanded state does not match its panel",
    "keyboard-button-space": "no response to Space",
    "keyboard-widget-activation": "not operable with the keyboard",
}
COLUMNS = ("#", "Proposed summary", "WCAG", "Severity", "Sample page", "Reach", "Evidence", "Steps to reproduce")


def cell(text):
    return re.sub(r"\s+", " ", str(text)).replace("|", "\\|").strip()


def words(slug):
    return " ".join(w.capitalize() for w in re.split(r"[-_ ]+", slug) if w)


def component(c):
    """A placeholder name: Site-wide for a cause on three or more templates, otherwise the template, or
    for the generic page template the last part of the sample page's path. At most four words."""
    if (c.get("templates_affected") or 0) >= 3:
        return "Site-wide"
    tmpl = (c.get("templates") or [""])[0]
    page = (c.get("pages") or [""])[0].split("?")[0]
    if tmpl == "front" or page == "/":
        return "Homepage"
    name = tmpl[5:] if tmpl.startswith("node:") and tmpl[5:] != "page" else ""
    return " ".join(words(name or ([s for s in page.split("/") if s] or ["Page"])[-1]).split()[:4])


def problem(c):
    if c["source"] == "contrast":
        return f"Text fails contrast: {c['title']}"
    if c["source"] == "browser":
        return f"{c['title']}: {PROBLEM.get(c['rule']) or c['rule'].replace('-', ' ')}"
    if c["source"] == "review":
        first = re.split(r"(?<=[.!?])\s", c["consequence"].strip(), maxsplit=1)[0].rstrip(".")
        return first if len(first) <= 140 else first[:137].rstrip() + "..."
    return c["title"]


def steps(c):
    if c["source"] == "review" and c.get("confirm_steps"):
        return " ".join(f"{i}. {s}" for i, s in enumerate(c["confirm_steps"], 1))
    page = (c.get("pages") or ["the sample page"])[0]
    where = f" (`{c['target']}`)" if c["source"] == "axe" and c.get("target") and "distinct target" not in c["target"] \
        and "missing target" not in c["target"] else ""
    return f"Open {page} in the local copy and find {c['title']}{where}. {c['consequence'].rstrip('.')}."


def evidence(c):
    paths = list(c.get("evidence") or [])
    if not paths:
        return f"axe rule {c['rule']}, in the Screaming Frog export" if c["source"] == "axe" else "none saved"
    return ", ".join(f"`{p}`" for p in paths[:3]) + (f" and {len(paths) - 3} more in report.json" if len(paths) > 3 else "")


def severity(c):
    if c["severity"] == "Unrated" and c.get("suggested_severity"):
        return f"Unrated (review suggests {c['suggested_severity']})"
    return c["severity"]


def render(report, findings, run_name):
    import assess
    L = claims.Ledger()
    for c in report.get("claims") or []:
        L.by_id[c["id"]] = c
    known = len(L.by_id)
    summary_of = {f["key"]: f for f in findings if f.get("key")}
    rows = [c for c in report["root_causes"] if not c.get("third_party") and not c["jira"]]
    sections = [
        ("A. Confirmed failures (axe, measured contrast, or confirmed by a person)",
         [c for c in rows if not c.get("best_practice") and not c.get("provisional") and not c.get("regression_of")]),
        ("B. Awaiting confirmation (browser checks and review; a person confirms each before it is filed)",
         [c for c in rows if not c.get("best_practice") and c.get("provisional") and not c.get("regression_of")]),
        ("C. Possible regressions (matches only closed issues; confirm the defect is back before reopening or filing)",
         [c for c in rows if not c.get("best_practice") and c.get("regression_of")]),
        ("D. Lower priority (axe best practice, not WCAG failures)", [c for c in rows if c.get("best_practice")]),
    ]
    out = [f"# Proposed Jira issues from run {run_name} (draft, not filed)", "",
           "This is a draft, not filed. Nothing here was sent to Jira. Each row is a root cause that matches no open "
           f"Jira issue. Tested on: {report.get('baseline') or 'an unrecorded copy'}. Reproduce each one on stage "
           "before filing. The `[Component]` in a summary is a placeholder from the template or page name; "
           "rename it. Causes inside third-party widgets are not listed.", ""]
    number = 0
    for title, group in sections:
        out += [f"## {title}", ""]
        if not group:
            out += ["None.", ""]
            continue
        cols = COLUMNS + (("Closed issue",) if title.startswith("C.") else ())
        out += ["| " + " | ".join(cols) + " |", "|" + "---|" * len(cols)]
        for c in group:
            number += 1
            was = [f"{k} ({summary_of.get(k, {}).get('status', 'closed')}: {summary_of.get(k, {}).get('summary', '')})"
                   for k in c.get("regression_of") or []]
            summary = f"[{component(c)}] {problem(c)}" + (
                f" (possible regression of {', '.join(c['regression_of'])})" if title.startswith("D.") and was else "")
            vals = [number, summary, ", ".join(c["criteria"]) or "best practice", severity(c),
                    (c.get("pages") or ["none"])[0], assess.reach_of(c, L), evidence(c), steps(c)]
            if title.startswith("C."):
                vals.append("; ".join(was))
            out.append("| " + " | ".join(cell(v) for v in vals) + " |")
        out.append("")
    assert len(L.by_id) == known, "the draft made a claim the report did not verify"
    return "\n".join(out)


def write(report, findings, out):
    path = Path(out) / "proposed-jira-issues.md"
    path.write_text(render(report, findings, Path(out).name))
    return path
