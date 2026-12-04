#!/usr/bin/env python3
"""Run a WCAG 2.1 AA assessment of a local DDEV site, end to end.

  run_assessment.py --project <ddev project root> [--out <dir>] [--site <name>]
                    [--findings findings.json] [--manual manual.json]
                    [--compare-to <earlier run dir>] [--max-templates 25]
                    [--crawl-list urls.txt] [--skip-crawl <existing frog export dir>]

Steps, each output kept in the run folder:
  1. discovery/ guarded site inventory and crawl list (unless supplied).
  2. frog/      Screaming Frog crawl, with stylesheet, inventory and axe coverage verified.
  3. pages.json representative pages per template; issues.json distinct roots and leads.
  4. checks/    Playwright keyboard, focus, zoom, reflow, spacing, hover, orientation and
                shortcut checks in Chromium, Firefox and WebKit, after the detector self-test.
  5. report.*   assess.py: 50 criteria, score, report.html, report.json, manual-worksheet.md.
  6. comparison.md when --compare-to names an earlier run.

The target always comes from DDEV; there is no URL argument.
"""
import argparse
import datetime as dt
import json
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
SKILL = HERE.parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(SKILL.parents[1] / "scripts" / "frog"))

import assess  # noqa: E402
import compare  # noqa: E402
import discover  # noqa: E402
import issues  # noqa: E402
import frog_inputs  # noqa: E402
import templates  # noqa: E402

CONFIG = SKILL / "config" / "accessibility-local.json"
TABS = ["Internal:All", "Accessibility:All", "Custom Extraction:All"]
BULK = ["Accessibility:All Violations", "Accessibility:All Incomplete"]
REQUIRED = {"mCrawlerMode": "RENDER", "mInspectAccessibility": "true", "mCrawlExternalLinks": "false",
            "mCrawlSitemaps": "false", "mCrawlCSS": "true", "mCrawlJavaScript": "true"}


def step(msg):
    print(f"[assess-accessibility] {msg}", flush=True)


def git_commit(root):
    p = subprocess.run(["git", "-C", str(root), "rev-parse", "--short", "HEAD"], capture_output=True, text=True)
    return p.stdout.strip() if p.returncode == 0 else None


def crawl(args, out):
    import frog_crawl  # the shared wrapper: test-lab/scripts/frog/frog_crawl.py
    try:
        target = frog_crawl.ddev_guard.resolve(args.project, start=False)
        url_list = args.crawl_list
        if not url_list:
            step("discovering local HTML pages and documents")
            url_list, count, warnings = discover.discover(
                target, out / "discovery", sample=args.search_sample,
                use_drupal=not args.no_drupal_inventory,
            )
            for warning in warnings:
                step(warning)
            step(f"discovered {count} HTML pages")
        step("crawling with Screaming Frog")
        res = frog_crawl.crawl(args.project, out / "frog", str(CONFIG), url_list=url_list,
                               tabs=TABS, bulk=BULK, required=REQUIRED, start=False, strict_origin=True,
                               verify_after_retry=True)
    except (frog_crawl.FrogError, frog_crawl.ddev_guard.GuardError, ValueError, OSError) as e:
        sys.exit(f"crawl refused or failed: {e}")
    (out / "frog-result.json").write_text(json.dumps(res, indent=1))
    for w in res.get("warnings", []):
        step(f"crawl warning: {w}")
    if res.get("crawl_status") != "Finished":
        sys.exit(f"crawl ended {res.get('crawl_status')!r}, not Finished; see {res['log']}")
    return res, url_list


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--project", required=True, help="DDEV project root")
    ap.add_argument("--out", help="run folder (default <project>/analysis-reports/accessibility-<date>)")
    ap.add_argument("--site", help="name shown on the report (default: DDEV project name)")
    ap.add_argument("--findings")
    ap.add_argument("--manual")
    ap.add_argument("--compare-to")
    ap.add_argument("--max-templates", type=int, default=25)
    ap.add_argument("--crawl-list", help="crawl only these URLs (all must be on the DDEV site)")
    ap.add_argument("--search-sample", default="parking", help="sample term for discovered search forms")
    ap.add_argument("--no-drupal-inventory", action="store_true", help="discover from links and sitemap only")
    ap.add_argument("--skip-crawl", help="reuse an existing Screaming Frog export folder")
    ap.add_argument("--browsers", default="chromium,firefox,webkit")
    a = ap.parse_args(argv)

    project = Path(a.project).expanduser().resolve()
    stamp = dt.datetime.now().strftime("%Y-%m-%d-%H%M")
    out = Path(a.out).expanduser().resolve() if a.out else project / "analysis-reports" / f"accessibility-{stamp}"
    out.mkdir(parents=True, exist_ok=True)

    if a.skip_crawl:
        frog_dir, meta = Path(a.skip_crawl).expanduser().resolve(), {}
        existing_list = frog_dir.parent.parent / "discovery" / "crawl-list.txt"
        url_list = a.crawl_list or (existing_list if existing_list.is_file() else None)
        step(f"reusing crawl exports in {frog_dir}")
    else:
        res, url_list = crawl(a, out)
        frog_dir = Path(res["output_dir"])
        meta = {k: res.get(k) for k in ("sf_version", "crawl_db_id", "crawl_urls", "ddev_project", "target_url",
                                         "config_path", "sandboxed", "local_only_proxy", "render_selftest",
                                         "render_retry_count", "retried_render_urls", "warnings")}
    meta["commit"] = git_commit(project)

    try:
        listed = [url.strip() for url in Path(url_list).read_text().splitlines() if url.strip()] if url_list else None
        data = frog_inputs.load(frog_dir, page_urls=listed)
        if not a.skip_crawl:
            actual = {frog_inputs.page_key(url) for url in data["pages"]}
            required = list(meta["retried_render_urls"])
            if not a.crawl_list:
                required += listed
            missing = sorted({url for url in required if frog_inputs.page_key(url) not in actual})
            if missing:
                raise frog_inputs.ExportError(f"Screaming Frog missed {len(missing)} discovered or retried HTML pages, "
                                              f"including {missing[0]}")
        rendered = frog_inputs.render_evidence(data)
        inventory = frog_inputs.inventory_evidence(data["pages"])
        grouped = issues.report(data)
        meta.update(render=rendered, axe_pages=len(data["axe_ran"]), issues=grouped["counts"],
                    inventory_populated_pages=inventory["populated_pages"])
        (out / "run-meta.json").write_text(json.dumps(meta, indent=1))
        (out / "inventory.json").write_text(json.dumps(inventory, indent=1))
        (out / "issues.json").write_text(json.dumps(grouped, indent=1))
        if not rendered["css_fetches"]:
            raise frog_inputs.ExportError("Screaming Frog fetched zero CSS resources")
        if unstyled := rendered["pages_without_stylesheet"]:
            raise frog_inputs.ExportError(f"No fetched stylesheet found in {len(unstyled)} rendered pages, "
                                          f"including {unstyled[0]}")
        if incomplete := [key for key, count in inventory["populated_pages"].items()
                          if count != len(data["pages"])]:
            raise frog_inputs.ExportError(f"Custom extraction inventory is incomplete: {', '.join(incomplete)}")
        pages_doc = templates.manifest(data["pages"], a.max_templates)
    except frog_inputs.ExportError as e:
        sys.exit(f"exports unusable: {e}")
    (out / "pages.json").write_text(json.dumps(pages_doc, indent=1))
    step(f"{len(data['pages'])} HTML pages crawled; axe ran on {len(data['axe_ran'])}; "
         f"{rendered['css_fetches']} CSS and {rendered['js_fetches']} JS resources fetched; "
         f"{pages_doc['templates_sampled']} templates sampled using {len(pages_doc['pages'])} pages")

    checks = HERE / "checks"
    if not (checks / "node_modules").is_dir():
        sys.exit(f"browser checks not installed: cd {checks} && npm ci && npx playwright install chromium firefox webkit")
    for label, extra in (("detector self-test", ["--self-test"]), ("browser checks", [])):
        step(f"running {label}")
        target = out / ("checks-selftest" if extra else "checks")
        p = subprocess.run(["node", "run.mjs", "--pages", str(out / "pages.json"), "--out", str(target),
                            "--browsers", a.browsers, *extra], cwd=checks)
        if p.returncode != 0:
            sys.exit(f"{label} failed (exit {p.returncode}); see {target}")

    site = a.site or meta.get("ddev_project") or project.name
    baseline = f"local DDEV {meta.get('ddev_project') or project.name}" + (f", commit {meta['commit']}" if meta.get("commit") else "")
    cli = ["--frog", str(frog_dir), "--pages", str(out / "pages.json"), "--checks", str(out / "checks"),
           "--out", str(out), "--site", site, "--baseline", baseline, "--meta", str(out / "run-meta.json")]
    for flag, val in (("--findings", a.findings), ("--manual", a.manual)):
        if val:
            cli += [flag, val]
    assess.main(cli, frog=data)

    if a.compare_to:
        before = Path(a.compare_to).expanduser() / "report.json"
        md = compare.markdown(json.loads(before.read_text()), json.loads((out / "report.json").read_text()))
        (out / "comparison.md").write_text(md)
        step(f"comparison -> {out / 'comparison.md'}")
    step(f"done: {out / 'report.html'}")


if __name__ == "__main__":
    main()
