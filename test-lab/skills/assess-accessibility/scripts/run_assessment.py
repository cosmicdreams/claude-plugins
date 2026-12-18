#!/usr/bin/env python3
"""Run a WCAG 2.1 AA assessment of a local DDEV site, end to end.

  run_assessment.py --project <ddev project root> [--out <dir>] [--site <name>]
                    [--findings findings.json] [--manual manual.json] [--states states.json]
                    [--compare-to <earlier run dir>] [--max-templates 25]
                    [--crawl-list urls.txt] [--skip-crawl <existing frog export dir>]

Steps, each output kept in the run folder:
  1. discovery/ guarded site inventory and crawl list (unless supplied).
  2. frog/      Screaming Frog crawl, with stylesheet, inventory and axe coverage verified.
  3. pages.json representative pages per template; issues.json distinct roots and leads.
  4. checks/    Playwright keyboard, focus, zoom, reflow, spacing, hover, orientation and
                shortcut checks, pixel contrast and evidence capture in Chromium, Firefox and
                WebKit on the representatives and any scripted states, after the detector self-test;
                then checks/repro/: each failing browser-check cause and High contrast cause run
                again on a fresh, settled page (repro.py).
  4b. documents.json and documents/  every discovered document fetched once per unique file and
                checked (documents.py).
  5. report.*   assess.py: 50 criteria, root causes, report.html, report.json, manual-worksheet.md,
                expert-guide.html.
  6. judgment/  judge.py prepare: one review packet per undecided criterion. Decide them, then
                run judge.py apply <run> to merge the proposals into the report.
  7. comparison.md and comparison.json when --compare-to names an earlier run (see compare.py).

run.json holds the reducer's inputs and a manifest of what produced the run, so `assess.py --run <folder>`
re-renders it without the original flags. run-meta.json `timing` holds wall seconds per stage.

The target always comes from DDEV; there is no URL argument.
"""
import argparse
import contextlib
import datetime as dt
import hashlib
import json
import re
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
SKILL = HERE.parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(SKILL.parents[1] / "scripts" / "frog"))

import assess  # noqa: E402
import compare  # noqa: E402
import discover  # noqa: E402
import documents  # noqa: E402
import issues  # noqa: E402
import frog_inputs  # noqa: E402
import judge  # noqa: E402
import templates  # noqa: E402
import repro  # noqa: E402
import transcript  # noqa: E402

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


def git_dirty(root):
    p = subprocess.run(["git", "-C", str(root), "status", "--porcelain", "--", str(root)], capture_output=True, text=True)
    return bool(p.stdout.strip()) if p.returncode == 0 else None


def sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest() if path and Path(path).is_file() else None


def axe_version(data):
    """axe-core's rules version (major.minor) from the Deque help URLs in the exports; None when absent."""
    for row in (data.get("violations") or []) + (data.get("incomplete") or []):
        if m := re.search(r"/rules/axe/(\d+(?:\.\d+)*)/", row.get("help_url") or ""):
            return m[1]
    return None


def manifest(meta, checks_meta, data, url_list):
    """What produced this run: the tool, its dependencies' versions and the inputs' hashes."""
    return {"tool_commit": git_commit(SKILL), "tool_dirty": git_dirty(SKILL),
            "screaming_frog": meta.get("sf_version"), "axe_rules": axe_version(data),
            "playwright": checks_meta.get("playwright"), "browsers": checks_meta.get("browsers"),
            "config_sha256": sha256(CONFIG), "crawl_list_sha256": sha256(url_list),
            "ddev_project": meta.get("ddev_project"), "site_commit": meta.get("commit")}


def inside(path, out):
    """A path as run.json records it: relative to the run folder when it lives there."""
    path = Path(path).expanduser().resolve()
    try:
        return str(path.relative_to(out))
    except ValueError:
        return str(path)


@contextlib.contextmanager
def timed(timing, stage):
    started = time.monotonic()
    try:
        yield
    finally:
        timing[stage] = round(timing.get(stage, 0) + time.monotonic() - started, 1)


def record_timing(out, timing):
    """Wall seconds per stage, in run-meta.json under `timing`."""
    path = Path(out) / "run-meta.json"
    meta = json.loads(path.read_text()) if path.is_file() else {}
    meta["timing"] = {**timing, "total": round(sum(timing.values()), 1)}
    path.write_text(json.dumps(meta, indent=1))


def crawl(args, out, timing):
    import frog_crawl  # the shared wrapper: test-lab/scripts/frog/frog_crawl.py
    try:
        target = frog_crawl.ddev_guard.resolve(args.project, start=False)
        url_list = args.crawl_list
        if not url_list:
            step("discovering local HTML pages and documents")
            with timed(timing, "discovery"):
                url_list, count, warnings = discover.discover(
                    target, out / "discovery", sample=args.search_sample,
                    use_drupal=not args.no_drupal_inventory,
                )
            for warning in warnings:
                step(warning)
            step(f"discovered {count} HTML pages")
        step("crawling with Screaming Frog")
        with timed(timing, "crawl"):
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
    ap.add_argument("--jira-links", help="jira-links.json of ticket-to-cause links a person recorded")
    ap.add_argument("--compare-to")
    ap.add_argument("--max-templates", type=int, default=25)
    ap.add_argument("--crawl-list", help="crawl only these URLs (all must be on the DDEV site)")
    ap.add_argument("--search-sample", default="parking", help="sample term for discovered search forms")
    ap.add_argument("--no-drupal-inventory", action="store_true", help="discover from links and sitemap only")
    ap.add_argument("--skip-crawl", help="reuse an existing Screaming Frog export folder")
    ap.add_argument("--browsers", default="chromium,firefox,webkit")
    ap.add_argument("--states", help="scripted page states (pages.json shape with states) to assess as well")
    ap.add_argument("--jobs-per-browser", default="2", help="parallel pages per browser, 1 to 3")
    a = ap.parse_args(argv)

    project = Path(a.project).expanduser().resolve()
    stamp = dt.datetime.now().strftime("%Y-%m-%d-%H%M")
    out = Path(a.out).expanduser().resolve() if a.out else project / "analysis-reports" / f"accessibility-{stamp}"
    out.mkdir(parents=True, exist_ok=True)
    timing = {}

    if a.skip_crawl:
        frog_dir = Path(a.skip_crawl).expanduser().resolve()
        earlier = frog_dir.parent.parent
        existing_list = earlier / "discovery" / "crawl-list.txt"
        url_list = a.crawl_list or (existing_list if existing_list.is_file() else None)
        previous = earlier / "frog-result.json"
        meta = ({k: v for k, v in json.loads(previous.read_text()).items() if k in ("sf_version", "ddev_project", "target_url")}
                if previous.is_file() else {})
        discovery_dir = earlier / "discovery"
        step(f"reusing crawl exports in {frog_dir}")
    else:
        res, url_list = crawl(a, out, timing)
        frog_dir = Path(res["output_dir"])
        discovery_dir = out / "discovery"
        meta = {k: res.get(k) for k in ("sf_version", "crawl_db_id", "crawl_urls", "ddev_project", "target_url",
                                         "config_path", "sandboxed", "local_only_proxy", "render_selftest",
                                         "render_retry_count", "retried_render_urls", "warnings")}
    meta["commit"] = git_commit(project)
    for key, name in (("discovered_pages", "discovery.json"), ("documents", "documents.json")):
        if (discovery_dir / name).is_file():
            doc = json.loads((discovery_dir / name).read_text())
            meta[key] = len(doc["pages"]) if key == "discovered_pages" else len(doc)

    verifying = time.monotonic()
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
    timing["verify"] = round(time.monotonic() - verifying, 1)
    step(f"{len(data['pages'])} HTML pages crawled; axe ran on {len(data['axe_ran'])}; "
         f"{rendered['css_fetches']} CSS and {rendered['js_fetches']} JS resources fetched; "
         f"{pages_doc['templates_sampled']} templates sampled using {len(pages_doc['pages'])} pages")

    checks = HERE / "checks"
    if not (checks / "node_modules").is_dir():
        sys.exit(f"browser checks not installed: cd {checks} && npm ci && npx playwright install chromium firefox webkit")
    for label, extra in (("detector self-test", ["--self-test"]), ("browser checks", [])):
        step(f"running {label}")
        target = out / ("checks-selftest" if extra else "checks")
        states = ["--states", str(Path(a.states).expanduser().resolve())] if a.states and not extra else []
        with timed(timing, "selftest" if extra else "checks"):
            p = subprocess.run(["node", "run.mjs", "--pages", str(out / "pages.json"), "--out", str(target),
                                "--browsers", a.browsers, "--jobs-per-browser", a.jobs_per_browser, *states, *extra],
                               cwd=checks)
        if p.returncode != 0:
            sys.exit(f"{label} failed (exit {p.returncode}); see {target}")
        if not extra:
            step(f"{len(transcript.write_all(target))} transcripts written beside the evidence")
            step("reproducing failing browser checks and High contrast on a fresh, settled page")
            with timed(timing, "repro"):
                try:
                    repro.run(target, log=step)
                except RuntimeError as e:
                    sys.exit(f"reproduction failed: {e}")

    if (out / "discovery" / "documents.json").is_file():
        step("checking every discovered document")
        with timed(timing, "documents"):
            try:
                documents.check(out, documents.ddev_guard.resolve(project, start=False), log=step)
            except (documents.ddev_guard.GuardError, RuntimeError) as e:
                sys.exit(f"document checks refused or failed: {e}")

    site = a.site or meta.get("ddev_project") or project.name
    baseline = f"local DDEV {meta.get('ddev_project') or project.name}" + (f", commit {meta['commit']}" if meta.get("commit") else "")
    run_date = dt.date.today().isoformat()
    cli = ["--frog", str(frog_dir), "--pages", str(out / "pages.json"), "--checks", str(out / "checks"),
           "--out", str(out), "--site", site, "--baseline", baseline, "--meta", str(out / "run-meta.json"), "--pdf",
           "--run-date", run_date]
    run = {"frog": inside(frog_dir, out), "pages": "pages.json", "checks": "checks", "site": site,
           "baseline": baseline, "meta": "run-meta.json", "run_date": run_date, "pdf": True,
           "findings": None, "manual": None, "crawl_list": None, "jira_links": None}
    for flag, key, val in (("--findings", "findings", a.findings), ("--manual", "manual", a.manual),
                           ("--jira-links", "jira_links", a.jira_links),
                           ("--crawl-list", "crawl_list", url_list)):
        if val:
            cli += [flag, str(Path(val).expanduser().resolve())]
            run[key] = inside(val, out)
    run["manifest"] = manifest(meta, assess.load_json(out / "checks" / "run-meta.json", {}), data, url_list)
    (out / "assess-args.json").write_text(json.dumps(cli, indent=1))
    (out / "run.json").write_text(json.dumps(run, indent=1))
    reducing = time.monotonic()
    assess.main(cli, frog=data, timing=timing)
    timing["reduce"] = round(time.monotonic() - reducing - timing.get("pdf", 0), 1)
    with timed(timing, "judge_prepare"):
        judge.prepare(out)
    record_timing(out, timing)

    if a.compare_to:
        before, _ = compare.load(a.compare_to)
        after, _ = compare.load(out)
        sc = compare.scope(after, out)
        (out / "comparison.md").write_text(compare.markdown(before, after, sc))
        (out / "comparison.json").write_text(json.dumps(compare.build(before, after, sc), indent=1))
        step(f"comparison -> {out / 'comparison.md'}")
    step(f"done: {out / 'report.html'}")


if __name__ == "__main__":
    main()
