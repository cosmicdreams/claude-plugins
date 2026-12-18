"""Group recurring axe targets, browser-check failures and pixel-contrast failures into root
causes, preserving separate violations and review leads."""
import json
import re
from urllib.parse import urlsplit

from assess import mapped
from templates import template_key

WIDGET = re.compile(
    r"google[_-]?translate|goog[_-]?(?:te|trans)|google\.[\w.]+/maps|googleapis\.com/maps|"
    r"mapbox|openstreetmap|maps\.google|youtube(?:-nocookie)?|vimeo|recaptcha|"
    r"brightcove|typeform|qualtrics|hotjar|addthis|sharethis",
    re.I,
)
FRAME_SRC = re.compile(r"""(?:i?frame)[^>]*?\bsrc\s*=\s*['"]((?:https?:)?//[^'"]+)""", re.I)
INDICES = re.compile(r":nth-(?:last-)?(?:child|of-type)\(\s*\d+\s*\)", re.I)
IDS = re.compile(r"""#[\w-]+|\[id\s*=\s*["'][^"']*["']\]|\s+id\s*=\s*(?:"[^"]*"|'[^']*')""", re.I)
NUMBER = re.compile(r"\d+")
IMPACTS = {name: i for i, name in enumerate(("", "minor", "moderate", "serious", "critical"))}


def normalize(target):
    target = IDS.sub("", INDICES.sub("", target))
    return " ".join(NUMBER.sub("", target).split()) or "(id-only or missing target)"


def fingerprint(text):
    """A subject as it identifies a cause across runs: lower case, run-specific counters removed."""
    return " ".join(NUMBER.sub("", str(text).lower()).split())


def third_party(target, source):
    if WIDGET.search(target):
        return True
    page_host = urlsplit(source).hostname
    return any(urlsplit(ref).hostname != page_host for ref in FRAME_SRC.findall(target))


def group(rows, pages):
    groups = {}
    for row in rows:
        rule = row["rule"] or row["issue"]
        selector = row.get("location") or row.get("html") or ""
        snippet = row.get("html") or selector
        target = normalize(selector)
        key = (rule, target)
        issue = groups.setdefault(key, {
            "rule": rule, "issue": row["issue"], "target": target, "criteria": set(),
            "impact": "", "urls": set(), "templates": set(), "instances": 0,
            "sample_url": row["url"], "sample_snippet": snippet, "third_party": False,
        })
        issue["instances"] += 1
        issue["urls"].add(row["url"])
        issue["templates"].add(template_key(pages[row["url"]]))
        issue["criteria"].update(mapped(row))
        if IMPACTS.get(row["impact"], 0) > IMPACTS.get(issue["impact"], 0):
            issue["impact"] = row["impact"]
        issue["third_party"] |= third_party(f"{selector} {snippet}", row["url"])

    for issue in groups.values():
        issue["pages_affected"] = len(issue["urls"])
        issue["templates_affected"] = len(issue["templates"])
        for field in ("criteria", "urls", "templates"):
            issue[field] = sorted(issue[field])
    return sorted(groups.values(), key=lambda item: (-item["instances"], item["rule"], item["target"]))


def _describe(node):
    if isinstance(node, dict):
        tag = str(node.get("tag") or node.get("element") or "").lower()
        text = " ".join(str(node.get("text") or node.get("label") or "").split())
        return f"{tag} '{text}'" if text else f"unnamed {tag}".strip()
    return " ".join(str(node).split())


def subject(row):
    """What a browser-check row is about, without run-specific counters: the element's
    role and visible text, so the same header button groups across templates."""
    try:
        ev = json.loads(row.get("evidence") or "{}")
    except (TypeError, ValueError):
        ev = {}
    if not isinstance(ev, dict):
        ev = {}
    if "expected" in ev and "active" in ev:
        text = f"{_describe(ev['expected'])} moves focus to {_describe(ev['active'])}"
    elif "element" in ev and "after" in ev:
        text = f"{_describe(ev['element'])} moves focus to {_describe(ev['after'])}"
    elif "trap" in ev:
        text = f"{ev.get('direction', '')} Tab stops at {_describe(ev['trap'])}".strip()
    elif isinstance(ev.get("targets"), list):
        ids = sorted({NUMBER.sub("", str(t.get("id", ""))) for t in ev["targets"]})
        text = f"expanded={ev.get('expanded')} controls #{', #'.join(ids)}"
    elif "element" in ev:
        text = _describe(ev["element"]) if isinstance(ev["element"], dict) else (
            f"{str(ev['element']).lower()} '{' '.join(str(ev.get('label') or '').split())}'"
            if row.get("check") == "control-name-role-state" else _describe(ev["element"]))
    elif "tag" in ev:
        text = _describe(ev)
    else:
        text = "(page level)"
    return text[:120] or "(page level)"


SETS = ("criteria", "pages", "templates", "browsers", "states", "evidence_folders", "base_pages", "state_pages")


def group_checks(rows, folders=None):
    """Failing browser-check rows grouped like axe issues: by check and normalised subject,
    across templates, states and browsers. `folders` maps (page, state, browser) to the
    evidence folder the runner wrote for that assessment."""
    folders = folders or {}
    groups = {}
    for row in rows:
        if row.get("result") != "fail":
            continue
        key = (row.get("check", ""), subject(row))
        g = groups.setdefault(key, {
            "check": key[0], "subject": key[1], "criteria": set(), "pages": set(), "templates": set(),
            "browsers": set(), "states": set(), "instances": 0, "sample_page": row.get("page"),
            "sample_browser": row.get("browser"), "sample_state": row.get("state"),
            "sample_evidence": str(row.get("evidence", ""))[:300], "evidence_folders": set(),
            "base_pages": set(), "state_pages": set(),
        })
        g["instances"] += 1
        g["criteria"].update(re.findall(r"\d\.\d\.\d+", str(row.get("criterion", ""))))
        g["pages"].add(row.get("page"))
        g["templates"].add(row.get("template") or row.get("page"))
        g["browsers"].add(row.get("browser"))
        if row.get("state"):
            g["states"].add(row["state"])
            g["state_pages"].add(f"{row.get('page')} ({row['state']})")
        else:
            g["base_pages"].add(row.get("page"))
        folder = folders.get((row.get("page"), row.get("state"), row.get("browser")))
        if folder:
            g["evidence_folders"].add(folder)
    # Content checks name every element differently (each news teaser, each tab). Elements a
    # check flags on one template only are one cause on that template.
    merged = {}
    for key, g in groups.items():
        if len(g["templates"]) == 1:
            m = merged.setdefault((g["check"], next(iter(g["templates"]))),
                                  {**g, "examples": [], "instances": 0, **{f: set() for f in SETS}})
            m["examples"].append(g["subject"])
            m["instances"] += g["instances"]
            for f in SETS:
                m[f] |= g[f]
        else:
            merged[key] = g
    out = []
    for g in merged.values():
        g["members"] = g.get("examples") or [g["subject"]]
        if "examples" in g:
            g["subject"] = (f"{len(g['examples'])} elements on {next(iter(g['templates']))}"
                            if len(g["examples"]) > 1 else g["examples"][0])
        # The cause's identity: the element, or the template for a run of elements on one template;
        # never the other templates the check happened to reach.
        g["fingerprint"] = fingerprint(f"elements on {next(iter(g['templates']))}" if len(g["members"]) > 1 and "examples" in g
                                       else g["subject"])
        if "examples" in g:
            g["examples"] = g["examples"][:4]
        # A page counts once, from its unscripted assessment; scripted states count separately.
        g["pages_affected"], g["states_affected"] = len(g["base_pages"]), len(g["state_pages"])
        g["templates_affected"] = len(g["templates"])
        for field in SETS:
            g[field] = sorted(g[field])
        g["evidence_folders"] = g["evidence_folders"][:6]
        out.append(g)
    return sorted(out, key=lambda g: (-g["templates_affected"], -g["instances"], g["check"], g["subject"]))


def group_contrast(doc, criterion="1.4.3", kinds=("text",)):
    """Pixel-contrast failures grouped by normalised selector and colour pair."""
    groups = {}
    for grp in (doc or {}).get("groups", []):
        if grp.get("criterion") != criterion or grp.get("kind", "text") not in kinds:
            continue
        for s in grp.get("samples", []):
            if s.get("result") != "fail":
                continue
            selector = " ".join(IDS.sub("", INDICES.sub("", grp.get("selector") or "")).split()) or "(no selector)"
            key = (grp.get("kind", "text"), selector, tuple(grp.get("foreground") or ()))
            g = groups.setdefault(key, {
                "criterion": criterion, "kind": key[0], "selector": key[1], "foreground": list(key[2]),
                "backgrounds": set(), "texts": [], "crop_texts": [], "pages": set(), "templates": set(),
                "browsers": set(), "states": set(), "instances": 0, "min_ratio": None,
                "threshold": s.get("threshold"), "crops": [], "base_pages": set(), "state_pages": set(),
            })
            g["instances"] += 1
            g["backgrounds"].add(tuple(grp.get("background") or ()))
            g["pages"].add(s.get("page")); g["templates"].add(s.get("template") or s.get("page"))
            g["browsers"].add(s.get("browser"))
            if s.get("state"):
                g["states"].add(s["state"])
                g["state_pages"].add(f"{s.get('page')} ({s['state']})")
            else:
                g["base_pages"].add(s.get("page"))
            t = " ".join(str(s.get("text") or "").split())[:60]
            if t and t not in g["texts"]:
                g["texts"].append(t)
            if s.get("ratio") is not None and (g["min_ratio"] is None or s["ratio"] < g["min_ratio"]):
                g["min_ratio"] = round(s["ratio"], 2)
                g["min_background"] = list(s.get("background") or grp.get("background") or [])
            if len(g["crops"]) < 4 and (new := [c for c in s.get("crops", []) if c not in g["crops"]][:2]):
                g["crops"] += new
                if t:
                    g["crop_texts"].append(t)
    out = []
    for g in groups.values():
        g["pages_affected"], g["states_affected"] = len(g["base_pages"]), len(g["state_pages"])
        g["templates_affected"] = len(g["templates"])
        for field in ("pages", "templates", "browsers", "states", "base_pages", "state_pages"):
            g[field] = sorted(g[field])
        # The title names the texts whose crops are shown first, then the others in reading order.
        g["texts"] = list(dict.fromkeys(g.pop("crop_texts") + g["texts"]))[:5]
        g["backgrounds"] = [list(b) for b in sorted(g["backgrounds"])][:5]
        out.append(g)
    return sorted(out, key=lambda g: (-g["templates_affected"], -g["instances"], g["selector"]))


def report(data):
    violations = group(data["violations"], data["pages"])
    leads = group(data["incomplete"], data["pages"])
    actionable = [issue for issue in violations if issue["criteria"]]
    return {"counts": {
        "violation_instances": len(data["violations"]), "distinct_violations": len(violations),
        "lead_instances": len(data["incomplete"]), "distinct_leads": len(leads),
        "distinct_wcag_violations": len(actionable),
        "failing_wcag_criteria": len({criterion for issue in actionable for criterion in issue["criteria"]}),
    }, "violations": violations, "leads": leads}
