"""Read Screaming Frog SEO Spider exports into plain Python structures.

Export file names are Screaming Frog's tab and filter names in snake_case (verified on
25.1.0). Every CSV starts with a UTF-8 byte-order mark.

Required files in the export folder:
  internal_all.csv            Internal:All (one row per crawled URL, custom extraction columns)
  accessibility_all.csv       Accessibility:All (per-page violation counts)
  all_violations.csv          bulk Accessibility:All Violations (one row per issue per page)
  all_incomplete.csv          bulk Accessibility:All Incomplete (axe "needs review")
Optional:
  custom_extraction_all.csv   Custom Extraction:All, when the extraction columns are not in internal_all.csv
"""
import csv
import re
from pathlib import Path
from urllib.parse import parse_qsl, unquote, urljoin, urlsplit, urlunsplit

INVENTORY = ["video", "audio", "captions", "media_iframe", "iframe", "autoplay", "form", "input",
             "personal_input", "search", "accesskey", "meta_refresh", "track", "marquee_blink",
             "autocomplete", "lang_elements", "pdf_links", "nav_landmark"]
INPUT_TYPES = ("button", "checkbox", "color", "date", "datetime-local", "email", "file", "hidden", "image",
               "month", "number", "password", "radio", "range", "reset", "search", "submit", "tel",
               "text", "time", "url", "week")
FULL_INVENTORY = INVENTORY + [f"input_{kind}" for kind in INPUT_TYPES]
REQUIRED = ["internal_all.csv", "accessibility_all.csv", "all_violations.csv", "all_incomplete.csv"]


class ExportError(RuntimeError):
    """The exports cannot support an assessment. The message says why and what to do."""


def read_csv(path):
    with open(path, newline="", encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


def rule_id(help_url):
    """axe rule id from a Deque help URL such as .../rules/axe/4.10/color-contrast?application=..."""
    path = (help_url or "").split("?")[0].rstrip("/")
    return path.rsplit("/", 1)[-1] if "/rules/" in path else ""


def criteria_in(text):
    """Success criteria named in a Guidelines cell, e.g. 'WCAG 2.1 AA, 1.4.3' -> ['1.4.3']."""
    return sorted(set(re.findall(r"(?<![\d.])([1-4]\.\d{1,2}\.\d{1,2})(?![\d.])", text or "")))


def _extraction_value(row, name):
    """Screaming Frog names extraction columns '<name> 1' (first match) or '<name>'."""
    for key in (f"{name} 1", name):
        if key in row:
            return row[key]
    return None


def _number(value):
    try:
        number = float(str(value).strip())
        return number if number >= 0 and number.is_integer() else None
    except ValueError:
        return None


def is_html_200(row):
    return row.get("Status Code") == "200" and "html" in row.get("Content Type", "").lower()


def page_key(url):
    parts = urlsplit(url)
    query = tuple(sorted(parse_qsl(parts.query, keep_blank_values=True), key=lambda pair: pair[0]))
    return parts.scheme, parts.netloc.lower(), unquote(parts.path or "/"), query


def load(folder, page_urls=None):
    folder = Path(folder)
    missing = [n for n in REQUIRED if not (folder / n).is_file()]
    if missing:
        raise ExportError(f"Missing Screaming Frog exports in {folder}: {', '.join(missing)}. "
                          "A missing file means the export failed, never that there were no issues.")

    resources = read_csv(folder / "internal_all.csv")
    internal = [r for r in resources if is_html_200(r)]
    if page_urls is not None:
        expected = {page_key(url) for url in page_urls}
        redirects = {page_key(r["Address"]): page_key(urljoin(r["Address"], r["Redirect URL"]))
                     for r in resources if (r.get("Status Code") or "").startswith("3") and r.get("Redirect URL")}
        pending = list(expected)
        while pending:
            dest = redirects.get(pending.pop())
            if dest and dest not in expected:
                expected.add(dest)
                pending.append(dest)
        internal = [row for row in internal if page_key(row["Address"]) in expected]
    if not internal:
        raise ExportError("internal_all.csv has no HTML pages with status 200; the crawl found nothing to assess.")
    extraction = {}
    if (folder / "custom_extraction_all.csv").is_file():
        extraction = {r["Address"]: r for r in read_csv(folder / "custom_extraction_all.csv")}

    pages = {}
    for r in internal:
        src = {**r, **extraction.get(r["Address"], {})}
        inv = {}
        for name in FULL_INVENTORY:
            v = _extraction_value(src, name)
            inv[name] = None if v is None else _number(v)
        pages[r["Address"]] = {
            "url": r["Address"],
            "title": r.get("Title 1", ""),
            "status": int(r["Status Code"]),
            "heading": _extraction_value(src, "error_heading") or r.get("H1-1", ""),
            "error_body": _number(_extraction_value(src, "error_body")),
            "word_count": int(r.get("Word Count") or 0),
            "stylesheets": [value for key, value in src.items()
                            if re.fullmatch(r"stylesheet_href(?: \d+)?", key or "") and value],
            "depth": int(r.get("Crawl Depth") or 0),
            "body_class": _extraction_value(src, "body_class") or "",
            "inventory": inv,
        }

    a11y = {r["Address"]: r for r in read_csv(folder / "accessibility_all.csv")}
    ran = [u for u in pages if _number(a11y.get(u, {}).get("All Violations")) is not None]
    if missing_axe := sorted(pages.keys() - set(ran)):
        raise ExportError(f"axe did not run on {len(missing_axe)} of {len(pages)} HTML pages, "
                          f"including {missing_axe[0]}")

    def issues(name):
        out = []
        for r in read_csv(folder / name):
            if r.get("Address") not in pages:
                continue
            out.append({
                "issue": r.get("Issue", ""), "url": r["Address"], "location": r.get("Location on Page", ""),
                "guidelines": r.get("Guidelines", ""), "impact": (r.get("User Impact", "") or "").lower(),
                "rule": rule_id(r.get("Help URL", "")), "help_url": r.get("Help URL", ""),
                "html": r.get("HTML", "") or r.get("HTML Snippet", ""),
                "description": r.get("Issue Description", ""), "fix": r.get("How To Fix", ""),
            })
        return out

    return {
        "pages": pages,
        "resources": resources,
        "axe_ran": sorted(ran),
        "violations": issues("all_violations.csv"),
        "incomplete": issues("all_incomplete.csv"),
        "inventory_available": any(v is not None for p in pages.values() for v in p["inventory"].values()),
    }



def asset_url(url):
    p = urlsplit(url)
    return urlunsplit((p.scheme, p.netloc.lower(), unquote(p.path), unquote(p.query), ""))


def render_evidence(data):
    """Match stylesheet links in rendered pages with successful SF CSS fetches."""
    css, javascript = set(), set()
    for row in data["resources"]:
        if row.get("Status Code") != "200":
            continue
        mime = row.get("Content Type", "").split(";")[0].lower()
        if mime == "text/css":
            css.add(asset_url(row["Address"]))
        if mime in {"text/javascript", "application/javascript", "application/x-javascript", "text/ecmascript",
                    "application/ecmascript"}:
            javascript.add(asset_url(row["Address"]))
    unstyled = [
        url for url, page in data["pages"].items()
        if not any(asset_url(urljoin(url, ref)) in css for ref in page["stylesheets"])
    ]
    return {"css_fetches": len(css), "js_fetches": len(javascript), "pages_without_stylesheet": sorted(unstyled),
            "styled_pages": len(data["pages"]) - len(unstyled)}


def inventory_evidence(pages):
    records = {url: page["inventory"] for url, page in pages.items()}
    populated = {key: sum(row[key] is not None for row in records.values()) for key in FULL_INVENTORY}
    totals = {key: sum(row[key] or 0 for row in records.values()) for key in FULL_INVENTORY}
    return {"source": "Screaming Frog rendered XPath extractions",
            "pages": records, "populated_pages": populated, "totals": totals}
