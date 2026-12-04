"""Group recurring axe targets, preserving separate violations and review leads."""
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
