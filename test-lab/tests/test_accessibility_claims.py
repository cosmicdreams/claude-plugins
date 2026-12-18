"""Tests for the claim ledger of test-lab:assess-accessibility.

Each seeded test puts back one count or fact defect the 2026-12-04 council found by hand and
asserts that claims.verify() catches it."""
import contextlib
import io
import json
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_accessibility_judgment as J  # noqa: E402
import test_assess_accessibility as T  # noqa: E402

import assess  # noqa: E402
import claims  # noqa: E402
import issues  # noqa: E402
import jira_findings  # noqa: E402

VARIANTS = {"/about?sort=asc": ("page-node-type-page", 2), "/about?tag=24-Hour": ("page-node-type-page", 2)}


class Ledger(T.Base):
    frog = J.RoundTwoCounts.frog
    widget = J.RoundThreeWording.widget

    def check(self, violations=(), rows=(), findings=(), contrast=None, extra_pages=None):
        """Reduce and render a fixture run; return the report and the claims that do not verify."""
        frog, pages = self.frog(violations, extra_pages=extra_pages)
        report = assess.reduce(frog, pages, list(rows), list(findings), {}, contrast=contrast)
        report.update(site="x", run_date="2026-12-04", baseline="local DDEV demo", meta={})
        assess.render(report, (Path(assess.__file__).parent.parent / "template" / "accessibility-report.html").read_text())
        run = assess.run_data(frog, list(rows), {}, list(findings), list(frog["pages"]), None)
        return report, claims.verify(report, run)

    def assertCaught(self, bad, claim_id):
        self.assertTrue(any(b.startswith(claim_id) for b in bad), f"{claim_id} not among {bad}")

    def widget_rows(self, browser, items):
        return [{"check": "control-name-role-state", "page": "/", "browser": browser, "result": "pass",
                 "evidence": json.dumps({"snapshot": f'- tab "{n}"' + (" [selected]" if sel else "")})}
                for n, sel in items]

    def jira(self):
        return jira_findings.convert([J.jira("MWS-1", ["1.3.1", "4.1.2"], ["/about"], "Field has no label", ["label"]),
                                      J.jira("MWS-2", ["2.4.7", "4.1.2"], ["/about"], "Field has no label", ["label"])])

    # A clean run: every claim verifies, and the kinds are all there.
    def test_a_clean_run_verifies_every_claim_of_every_kind(self):
        rows = self.widget_rows("chromium", [("A", True), ("B", True)]) + self.widget_rows("firefox", [("A", True), ("B", False)])
        report, bad = self.check(self.widget() + [T.violation("label", p) for p in ("/about", "/about?sort=asc")],
                                 rows, self.jira(), extra_pages=VARIANTS)
        self.assertEqual(bad, [])
        self.assertEqual(sorted(claims.tally(report)), ["browser", "count", "jira", "universal", "verdict"])

    def test_every_printed_key_number_is_the_text_of_a_claim(self):
        report, _ = self.check([T.violation("label", p) for p in ("/about", "/about?sort=asc")], extra_pages=VARIANTS)
        texts = {c["id"]: c["text"] for c in report["claims"]}
        self.assertEqual(texts["coverage.distinct_pages"], "4")
        self.assertEqual(texts["coverage.urls"], "6")
        cause = next(c["id"] for c in report["root_causes"] if c["rule"] == "label")
        self.assertEqual(texts[f"cause.{cause}.pages"], "1 page")
        self.assertEqual(texts[f"cause.{cause}.variants"], "1 filter, sort or search variant")

    # Council round 2: "affects 49 pages" was 1 page and 48 query-string variants.
    def test_seeded_query_string_variants_counted_as_pages_fail(self):
        with mock.patch.object(assess, "page_reach", lambda paths: (len({p for p in paths if p}), 0)):
            report, bad = self.check([T.violation("label", p) for p in ("/about", "/about?sort=asc", "/about?tag=24-Hour")],
                                     extra_pages=VARIANTS)
        cause = next(c["id"] for c in report["root_causes"] if c["rule"] == "label")
        self.assertCaught(bad, f"cause.{cause}.pages")
        self.assertCaught(bad, "crit.4.1.2.pages")

    # Council round 3: the coverage line called 784 crawled URLs distinct pages (705).
    def test_seeded_crawled_urls_used_as_distinct_pages_fail(self):
        real = assess.reduce

        def urls_as_pages(frog, *a, **kw):
            report = real(frog, *a, **kw)
            report["coverage"]["distinct_pages_crawled"] = len(frog["pages"])
            return report
        with mock.patch.object(assess, "reduce", urls_as_pages):
            _, bad = self.check([T.violation("label", "/about")], extra_pages=VARIANTS)
        self.assertCaught(bad, "coverage.distinct_pages")

    # Council round 3: each of three merged tab-widget rules printed the merged total, 58,
    # where axe found 6, 26 and 26.
    def test_seeded_merged_total_printed_for_each_rule_fails(self):
        real = assess.merge_axe

        def without_per_rule(causes):
            return [{k: v for k, v in c.items() if k != "per_rule"} for c in real(causes)]
        with mock.patch.object(assess, "merge_axe", without_per_rule):
            report, bad = self.check(self.widget())
        row = {r["id"]: r for r in report["criteria"]}["4.1.2"]
        self.assertIn("aria-roles: 10 instances", row["evidence"])
        self.assertCaught(bad, "crit.4.1.2.axe.aria-roles.instances")
        self.assertCaught(bad, "crit.4.1.2.axe.aria-required-children.instances")

    def test_per_rule_counts_ignore_the_rows_of_a_cause_set_aside(self):
        frog, pages = self.frog(self.widget())
        cid = next(c["id"] for c in assess.reduce(frog, pages, [], [], {})["root_causes"] if c["rule"] == "aria-required-children")
        report = assess.reduce(frog, pages, [], [], {"suppress": [{"id": cid, "reason": "not a defect"}]})
        report.update(site="x", run_date="2026-12-04", baseline="", meta={})
        assess.render(report, (Path(assess.__file__).parent.parent / "template" / "accessibility-report.html").read_text())
        self.assertEqual(claims.verify(report, assess.run_data(frog, [], {}, [], None, None)), [])

    # Council round 1: "pages (6)" listed 5; a stated count must match the list it counts.
    def test_seeded_list_shorter_than_its_stated_count_fails(self):
        real = issues.group_checks
        rows = [J.check("2.4.7", "focus-pixel-difference", "/about", "chromium", {"element": "A", "label": "Go"},
                        state=s) for s in ("open", "closed")]

        def drop_one_state(*a, **kw):
            groups = real(*a, **kw)
            for g in groups:
                g["state_pages"] = g["state_pages"][1:]
            return groups
        with mock.patch.object(issues, "group_checks", drop_one_state):
            report, bad = self.check(rows=rows)
        cause = next(c for c in report["root_causes"] if c["source"] == "browser")
        self.assertEqual((cause["states_affected"], len(cause["state_pages"])), (2, 1))
        self.assertCaught(bad, f"cause.{cause['id']}.states")

    # Council round 3: the Found column summed past the matched issues because an issue counted as
    # found under every criterion it names.
    def test_seeded_found_column_exceeding_matched_fails(self):
        real = assess.validate

        def found_everywhere(report, *a, **kw):
            v = real(report, *a, **kw)
            for cid, row in v["per_criterion"].items():
                row["found"] = sum(i["found"] for i in v["issues"] if cid in i["criteria"])
            return v
        with mock.patch.object(assess, "validate", found_everywhere):
            report, bad = self.check([T.violation("label", "/about")], findings=self.jira())
        v = report["validation"]
        self.assertEqual((v["found"], sum(x["found"] for x in v["per_criterion"].values())), (2, 4))
        self.assertCaught(bad, "jira.2.4.7.found")
        self.assertCaught(bad, "jira.found_sum")

    # Council round 4: "in Chromium several tabs read as selected at once", from reads of one tab at a time.
    def test_seeded_several_selected_from_separate_reads_fails(self):
        rows = self.widget_rows("chromium", [("A", True), ("B", True)]) + self.widget_rows("firefox", [("A", True), ("B", False)])
        with mock.patch.object(assess, "one_selected", lambda per: sorted(b for b, v in per.items() if any(v.values()))):
            report, bad = self.check(self.widget(), rows)
        self.assertIn("one selected tab in Chromium and Firefox", json.dumps(report["root_causes"]))
        self.assertCaught(bad, "widget./.tab.one_selected")



class StopsTheRender(J.JudgeFixture):
    def test_a_mismatch_stops_the_render_and_writes_nothing(self):
        fx = self
        (fx.run_dir / "report.html").unlink()
        real = assess.page_reach
        err = io.StringIO()
        with mock.patch.object(assess, "page_reach", lambda paths: (real(paths)[0] + 1, real(paths)[1])), \
                contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err), \
                self.assertRaises(SystemExit) as stop:
            assess.main(["--run", str(fx.run_dir)])
        self.assertIn("do not match the run data; nothing was written", str(stop.exception))
        self.assertIn("claim: coverage.distinct_pages (coverage line): the report says", err.getvalue())
        self.assertFalse((fx.run_dir / "report.html").exists())


if __name__ == "__main__":
    unittest.main()
