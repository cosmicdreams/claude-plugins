#!/usr/bin/env python3
"""Group crawled pages by template and choose representatives.

The Playwright checks use two pages for templates with more than 50 pages and one otherwise. The template key comes from Drupal's body classes when the crawl extracted them
(page-node-type-*, path-frontpage, path-taxonomy, path-user, page-view-*). Otherwise it
falls back to the first path segment and the path depth.

Usage: templates.py <frog_export_dir> <out pages.json> [--max N]
"""
import argparse
import json
import re
import sys
from collections import defaultdict
from pathlib import Path
from urllib.parse import unquote, urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parent))
import frog_inputs  # noqa: E402
from discover import ERROR_PATH  # noqa: E402

DRUPAL = [
    (r"\bpath-frontpage\b", lambda m: "front"),
    (r"\bpage-node-type-([\w-]+)", lambda m: f"node:{m[1]}"),
    (r"\bnode--type-([\w-]+)", lambda m: f"node:{m[1]}"),
    (r"\bpage-view-([\w-]+)", lambda m: f"view:{m[1]}"),
    (r"\bpath-taxonomy\b", lambda m: "taxonomy"),
    (r"\bpath-user\b", lambda m: "user"),
]


def template_key(page):
    for pattern, name in DRUPAL:
        m = re.search(pattern, page.get("body_class") or "")
        if m:
            return name(m)
    path = urlsplit(page["url"]).path.strip("/")
    if not path:
        return "front"
    parts = path.split("/")
    return f"path:/{parts[0]}" + (f" (depth {len(parts)})" if len(parts) > 1 else "")


ERROR_HEADING = re.compile(
    r"^(?:(?:error\s*)?(?:403|404)\b|(?:page |content )?not found\b|access denied\b|"
    r"forbidden\b|unauthorized\b|you are not authorized to access this page\b|"
    r"(?:an |unexpected |server )?error(?: occurred|\s*[|:–-]|$))", re.I
)


def eligible(page):
    return (page.get("status") == 200 and not page.get("error_body")
            and not ERROR_PATH.search(unquote(urlsplit(page["url"]).path))
            and not any(ERROR_HEADING.search((page.get(key) or "").strip()) for key in ("title", "heading")))


def choose(pages, limit):
    groups = defaultdict(list)
    for page in pages.values():
        if eligible(page):
            groups[template_key(page)].append(page)
    ordered = sorted(groups.items(), key=lambda kv: (-len(kv[1]), kv[0]))
    chosen, skipped = ordered[:limit], ordered[limit:]
    reps = []
    for key, members in chosen:
        typical = min(members, key=lambda p: (bool(urlsplit(p["url"]).query), p["depth"], len(p["url"]), p["url"]))
        selected = [(typical, "typical: shortest URL at minimum crawl depth, preferring the base page")]
        if len(members) > 50:
            heavy = min((p for p in members if p is not typical), key=lambda p: (-p.get("word_count", 0), p["url"]))
            selected.append((heavy, "content-heavy: highest rendered word count among the remaining pages"))
        for page, reason in selected:
            url = urlsplit(page["url"])
            path = (url.path or "/") + (f"?{url.query}" if url.query else "")
            reps.append({"path": path, "url": page["url"], "template": key, "count": len(members),
                         "reason": reason, "word_count": page.get("word_count", 0)})
    return reps, [{"template": k, "count": len(v)} for k, v in skipped]


def manifest(pages, limit):
    reps, skipped = choose(pages, limit)
    origins = {f"{urlsplit(u).scheme}://{urlsplit(u).netloc}" for u in pages}
    if len(origins) != 1:
        raise frog_inputs.ExportError(f"Crawl must use one origin; found {sorted(origins)}")
    if not reps:
        raise frog_inputs.ExportError("No successful, non-error pages available for template sampling")
    coverage = {rep["template"]: rep["count"] for rep in reps}
    return {"origin": origins.pop(), "pages": reps, "templates_not_sampled": skipped,
            "pages_crawled": len(pages), "templates_sampled": len(coverage),
            "pages_covered_by_sampled_templates": sum(coverage.values())}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("frog_dir")
    ap.add_argument("out")
    ap.add_argument("--max", type=int, default=25, help="most templates to sample (largest first)")
    a = ap.parse_args(argv)
    data = frog_inputs.load(a.frog_dir)
    doc = manifest(data["pages"], a.max)
    Path(a.out).write_text(json.dumps(doc, indent=1))
    print(f"{doc['templates_sampled']} templates sampled covering {doc['pages_covered_by_sampled_templates']} of "
          f"{doc['pages_crawled']} pages; {len(doc['templates_not_sampled'])} templates not sampled -> {a.out}")


if __name__ == "__main__":
    main()
