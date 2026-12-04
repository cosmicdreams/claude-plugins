"""Fixture coverage for discovery, template sampling and grouped axe exports."""
import csv
import json
import sys
import tempfile
import unittest
from email.message import Message
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import Request

from test_assess_accessibility import INTERNAL, make_export, violation

SCRIPTS = Path(__file__).resolve().parents[1] / "skills" / "assess-accessibility" / "scripts"
sys.path.insert(0, str(SCRIPTS))

import discover  # noqa: E402
import frog_inputs  # noqa: E402
import issues  # noqa: E402
import templates  # noqa: E402

ORIGIN = "https://demo.ddev.site/"
TARGET = discover.ddev_guard.Target("demo", "", ORIGIN, ["demo.ddev.site"])


class Discovery(unittest.TestCase):
    def test_sitemap_urls_are_localized_and_pager_keeps_only_page_one(self):
        url = discover.page_url("https://production.invalid/list?page=1#content", ORIGIN, TARGET, sitemap=True)
        self.assertEqual(url, ORIGIN + "list?page=1")
        for query in ("page=0", "page=2", "f%5B0%5D=topic&page=2", "page%5B0%5D=3", "page=1&page=2"):
            with self.subTest(query=query):
                self.assertIsNone(discover.page_url("list?" + query, ORIGIN, TARGET))
        self.assertEqual(discover.page_url("list?sort=asc&f[0]=topic&page=1&utm_source=test", ORIGIN, TARGET),
                         ORIGIN + "list?f%5B0%5D=topic&page=1&sort=asc")

    def test_remote_origins_and_state_change_paths_are_refused(self):
        for url in ("https://production.invalid/", "//demo.ddev.site.invalid/", "//demo.ddev.site:444/",
                    "https://demo.ddev.site@production.invalid/", "/user/logout", "/node/123/edit", "/site-login",
                    "/calendar-event-update", "/samlassertion",
                    "http://127.0.0.1:1234/", "/%61dmin"):
            with self.subTest(url=url):
                self.assertIsNone(discover.page_url(url, ORIGIN, TARGET))
        redirects = discover.LocalRedirects(TARGET)
        with self.assertRaisesRegex(HTTPError, "off-site") as raised:
            redirects.redirect_request(Request(ORIGIN), None, 302, "Found", Message(),
                                       "https://production.invalid/")
        raised.exception.close()

    def test_local_discovery_follows_sitemap_search_and_links_separately_from_documents(self):
        hits = set()
        sitemap = ("<sitemapindex><sitemap><loc>https://production.invalid/child.xml</loc>"
                   "</sitemap></sitemapindex>")
        sitemap_child = '<urlset><url><loc>https://production.invalid/seed</loc></url></urlset>'
        home = ('<a href="/docs/sample.pdf">Guide</a><a href="/news?page=1">Next</a>'
                '<a href="/news?page=2">Later</a><a href="/redirect">Redirect</a>'
                '<form action="/search" role="search"><input name="q" type="search"></form>')
        responses = {"/": home, "/sitemap.xml": sitemap, "/child.xml": sitemap_child,
                     "/seed": '<a href="/hidden">Hidden candidate</a>',
                     "/redirect": "", "/news": "", "/search": ""}

        class Fixture(BaseHTTPRequestHandler):
            def do_GET(self):
                hits.add(self.path)
                path = urlsplit(self.path).path
                status = 302 if path == "/redirect" else 200 if path in responses else 404
                self.send_response(status)
                if status == 302:
                    self.send_header("Location", "https://production.invalid/")
                mime = "application/xml" if path.endswith(".xml") else "text/html"
                self.send_header("Content-Type", mime)
                self.end_headers()
                self.wfile.write(responses.get(path, "").encode())

            def log_message(self, *args):
                pass

        with ThreadingHTTPServer(("127.0.0.1", 0), Fixture) as server, tempfile.TemporaryDirectory() as tmp:
            thread = Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                origin = f"http://127.0.0.1:{server.server_port}"
                target = discover.ddev_guard.Target("fixture", "", origin, ["127.0.0.1"])
                folder = Path(tmp)
                urls, total, warnings = discover.discover(target, folder, sample="sample")
            finally:
                server.shutdown()
                thread.join()
            self.assertEqual(total, 4)
            self.assertEqual(urls.read_text().splitlines(), [
                origin + "/", origin + "/news?page=1", origin + "/search?q=sample", origin + "/seed",
            ])
            self.assertFalse(warnings)
            self.assertNotIn("/docs/sample.pdf", hits)
            self.assertEqual(list(json.loads((folder / "documents.json").read_text())), [origin + "/docs/sample.pdf"])


class Sampling(unittest.TestCase):
    def test_error_replies_are_ineligible_even_with_a_success_status(self):
        paths = {"/404": ("Missing", "", 200), "/403-cover": ("403: Forbidden", "", 200),
                 "/rabbit-hole": ("A page", "Access denied", 200),
                 "/error-title": ("Page not found | Demo", "", 200),
                 "/not-public": ("Hidden", "", 403), "/real-page": ("A page", "Welcome", 200)}
        pages = {path: {"url": ORIGIN.rstrip("/") + path, "title": title, "heading": heading,
                        "status": status, "depth": 0, "body_class": "node--type-page"}
                 for path, (title, heading, status) in paths.items()}
        reps, _ = templates.choose(pages, 25)
        self.assertEqual([rep["path"] for rep in reps], ["/real-page"])

    def test_large_template_selects_distinct_typical_and_content_heavy_pages(self):
        paths = ["/a"] + [f"/story/{n}" for n in range(49)] + ["/long?sort=asc"]
        pages = {ORIGIN.rstrip("/") + path: {"url": ORIGIN.rstrip("/") + path,
                 "word_count": index, "depth": 0, "status": 200, "body_class": "node--type-page"}
                 for index, path in enumerate(paths)}
        manifest = templates.manifest(pages, 25)
        self.assertEqual([rep["path"] for rep in manifest["pages"]], ["/a", "/long?sort=asc"])
        self.assertEqual(manifest["templates_sampled"], 1)
        self.assertEqual(manifest["pages_covered_by_sampled_templates"], 51)
        self.assertTrue(all(rep["reason"] for rep in manifest["pages"]))


class RenderEvidence(unittest.TestCase):
    def test_export_scopes_html_to_crawl_list_instead_of_frame_documents(self):
        with tempfile.TemporaryDirectory() as folder:
            path = make_export(folder)
            with (path / "internal_all.csv").open("a", encoding="utf-8", newline="") as file:
                writer = csv.DictWriter(file, fieldnames=INTERNAL)
                writer.writerow({"Address": ORIGIN + "media/oembed", "Status Code": "200",
                                 "Content Type": "text/html"})
            with self.assertRaisesRegex(frog_inputs.ExportError, "axe did not run on 1"):
                frog_inputs.load(path)
            data = frog_inputs.load(path, page_urls=[ORIGIN, ORIGIN + "news/a"])
            self.assertEqual(sorted(data["pages"]), [ORIGIN, ORIGIN + "news/a"])
            self.assertEqual(len(data["resources"]), 6)

    def test_uses_successful_css_fetches_matching_the_rendered_page(self):
        a, b, c = (ORIGIN + path for path in ("a", "b", "nested/c"))
        css = ORIGIN + "site.css?v=1"
        data = {
            "pages": {a: {"stylesheets": ["/site.css?v=1"]},
                      b: {"stylesheets": ["/site.css?v=2"]},
                      c: {"stylesheets": ["../site.css?v=1"]}},
            "resources": [
                {"Status Code": "200", "Content Type": "text/css; charset=utf-8", "Address": css},
                {"Status Code": "404", "Content Type": "text/css", "Address": ORIGIN + "site.css?v=2"},
                {"Status Code": "200", "Content Type": "text/javascript", "Address": ORIGIN + "app.js"},
            ],
        }
        self.assertEqual(frog_inputs.render_evidence(data), {
            "css_fetches": 1, "js_fetches": 1, "styled_pages": 2, "pages_without_stylesheet": [b],
        })


class Grouping(unittest.TestCase):
    def test_bulk_results_group_repeated_targets_and_keep_leads_separate(self):
        def row(path, selector, impact="Serious"):
            return {**violation("color-contrast", path, impact=impact), "Location on Page": selector}

        with tempfile.TemporaryDirectory() as folder:
            shared = ".goog-te-menu iframe:nth-of-type(2) > #widget-11 .caption-8"
            violations = [row("/", shared), row("/about", shared.replace("11", "12"), "Critical"),
                          row("/news/a", ".main-content")]
            leads = [row("/", shared)]
            result = issues.report(frog_inputs.load(make_export(folder, violations, leads)))
        self.assertEqual(result["counts"], {"violation_instances": 3, "distinct_violations": 2,
                         "lead_instances": 1, "distinct_leads": 1, "distinct_wcag_violations": 2,
                         "failing_wcag_criteria": 1})
        widget = result["violations"][0]
        self.assertEqual(widget["criteria"], ["1.4.3"])
        self.assertEqual(widget["impact"], "critical")
        self.assertEqual(widget["pages_affected"], 2)
        self.assertEqual(widget["templates_affected"], 2)
        self.assertTrue(widget["third_party"])
        self.assertEqual(result["leads"][0]["sample_snippet"], shared)
