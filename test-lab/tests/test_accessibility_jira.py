"""Tests for Jira matching against closed issues, recorded ticket-to-cause links, and the draft
proposed-jira-issues.md of test-lab:assess-accessibility. The link cases come from the 2026-12-04
council: MWS-516 and MWS-525 credited to one cause, and MWS-520 credited to the wrong filter control."""
import contextlib
import io
import json
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_accessibility_judgment as J  # noqa: E402
import test_assess_accessibility as T  # noqa: E402

import assess  # noqa: E402
import claims  # noqa: E402
import jira_draft  # noqa: E402
import jira_findings  # noqa: E402

TEMPLATE = (Path(assess.__file__).parent.parent / "template" / "accessibility-report.html").read_text()


def closed(key, criteria, pages=(), summary="", rules=(), status="Resolved"):
    return J.jira(key, criteria, pages, summary, rules, status=status, open_=False)


class Fixture(T.Base):
    frog = J.RoundTwoCounts.frog

    def reduce(self, tickets, violations=(), incomplete=(), rows=(), links=None, proposals=None):
        frog, pages = self.frog(violations, incomplete)
        self.run = (frog, pages)
        return assess.reduce(frog, pages, list(rows), jira_findings.convert(tickets), {}, jira_links=links,
                             proposals=proposals)

    def render(self, report):
        report.update(site="x", run_date="2026-12-04", baseline="local DDEV demo", meta={})
        return assess.render(report, TEMPLATE)

    def cause(self, report, rule=None, title=None):
        return next(c for c in report["root_causes"] if (rule is None or c["rule"] == rule) and (title is None or c["title"] == title))


class ClosedIssues(Fixture):
    def test_converter_keeps_closed_relevant_issues_marked_done_and_never_decides(self):
        rows = [J.jira("A-1", ["2.4.7"], ["/x"]), closed("A-2", ["1.1.1"], ["/y"], status="Done"),
                J.jira("A-3", [], relevant=False), closed("A-4", [], status="Done") | {"relevant": False}]
        out = {f["key"]: f for f in jira_findings.convert(rows)}
        self.assertEqual(sorted(out), ["A-1", "A-2"])
        self.assertEqual(out["A-2"]["status_category"], "done")
        self.assertNotIn("status_category", out["A-1"])
        self.assertIs(out["A-2"]["decides"], False)
        self.assertEqual([assess.is_open(out[k]) for k in sorted(out)], [True, False])
        # A status the old code did not know as closed is still closed by its category.
        self.assertFalse(assess.is_open({"status": "Won't Fix", "status_category": "done"}))

    def test_a_cause_matched_only_by_a_closed_issue_is_a_possible_regression_not_new(self):
        tickets = [closed("MWS-30", ["1.4.3"], ["/about"], "Color Contrast is too low", ["color-contrast"]),
                   J.jira("MWS-99", ["2.4.2"], ["/other"], "[Global] titles")]
        report = self.reduce(tickets, [T.violation("color-contrast", "/about")])
        cause = self.cause(report, "color-contrast")
        self.assertEqual((cause["jira"], cause["regression_of"], cause["new"]), ([], ["MWS-30"], False))
        page = self.render(report)
        self.assertIn("Regression of MWS-30?", page)
        self.assertIn("Possible regression: ", page)
        keys = re.findall(r'<p class="item__key">(.*?)<span class="item__crit">', page, re.S)
        entry = [k for k in keys if "MWS-30" in k]
        self.assertEqual(len(entry), 1)
        self.assertIn("Regression of MWS-30?", entry[0])
        self.assertNotIn("tag--new", entry[0])
        self.assertIn("0 have no Jira issue yet", page)
        self.assertIn("1 may be a regression of a closed issue", page)
        # Validation counts stay over open issues: the closed ticket is neither known nor found.
        v = report["validation"]
        self.assertEqual((v["known"], v["found"]), (1, 0))
        self.assertEqual([i["key"] for i in v["issues"]], ["MWS-99"])
        self.assertEqual(v["new_findings"], [])

    def test_the_claims_for_the_new_and_regression_counts_verify_and_catch_a_wrong_count(self):
        tickets = [closed("MWS-30", ["1.4.3"], ["/about"], "Color Contrast", ["color-contrast"])]
        report = self.reduce(tickets, [T.violation("color-contrast", "/about"), T.violation("label", "/about")])
        self.render(report)
        frog, _ = self.run
        data = assess.run_data(frog, [], {}, jira_findings.convert(tickets), list(frog["pages"]), None)
        self.assertEqual(claims.verify(report, data), [])
        texts = {c["id"]: c["text"] for c in report["claims"]}
        self.assertEqual((texts["causes.new"], texts["causes.regression"]), ("1", "1"))
        next(c for c in report["claims"] if c["id"] == "causes.regression")["value"] = 2
        self.assertTrue(any(b.startswith("causes.regression") for b in claims.verify(report, data)))

    def test_an_open_match_wins_over_a_closed_one(self):
        tickets = [closed("MWS-30", ["1.4.3"], ["/about"], "Color Contrast", ["color-contrast"]),
                   J.jira("MWS-31", ["1.4.3"], ["/about"], "Color Contrast again", ["color-contrast"])]
        cause = self.cause(self.reduce(tickets, [T.violation("color-contrast", "/about")]), "color-contrast")
        self.assertEqual((cause["jira"], cause["regression_of"], cause["new"]), (["MWS-31"], [], False))

    def test_a_closed_issue_decides_no_criterion_and_is_not_a_known_issue(self):
        tickets = [closed("MWS-30", ["2.4.2"], ["/about"], "Titles")]
        report = self.reduce(tickets)
        row = {r["id"]: r for r in report["criteria"]}["2.4.2"]
        self.assertNotEqual(row["status"], "not_compliant")
        self.assertIsNone(report["validation"])


class Links(Fixture):
    def flight_status(self, links=None):
        times = T.violation("color-contrast", "/about")
        times["Location on Page"] = ".flight-status-delayed.flight-table-row > .col-scheduled > .scheduled-time"
        tickets = [J.jira("MWS-516", ["1.4.3"], ["/about"], "[Flight Status] Flight times fail contrast", ["color-contrast"]),
                   J.jira("MWS-525", ["1.4.3"], ["/about"], "[Flight Status] Terminal C badge fails contrast", ["color-contrast"])]
        for t, comp in zip(tickets, ("Flight status time text", "Terminal C badge")):
            t["component"] = comp
        return self.reduce(tickets, [times], links=links)

    # Council: MWS-516 and MWS-525 were both credited to the scheduled-time row.
    def test_same_forces_a_match_and_not_same_forbids_one(self):
        base = self.flight_status()
        cid = self.cause(base, "color-contrast")["id"]
        self.assertIn("MWS-516", self.cause(base, "color-contrast")["jira"])
        links = [{"cause": cid, "key": "MWS-516", "relation": "not_same", "by": "Dana", "date": "2026-12-05"},
                 {"cause": cid, "key": "MWS-525", "relation": "same", "by": "Dana", "date": "2026-12-05"}]
        report = self.flight_status(links)
        self.assertEqual(self.cause(report, "color-contrast")["jira"], ["MWS-525"])
        self.assertEqual(report["jira_links_unmatched"], [])
        self.assertEqual((report["validation"]["known"], report["validation"]["found"]), (2, 1))

    def test_a_same_link_to_a_closed_ticket_makes_a_regression(self):
        tickets = [closed("MWS-44", ["4.1.2"], ["/zzz"], "Map has no name")]
        base = self.reduce(tickets, [T.violation("label", "/about")])
        cid = self.cause(base, "label")["id"]
        self.assertEqual(self.cause(base, "label")["regression_of"], [])
        report = self.reduce(tickets, [T.violation("label", "/about")], links=[{"cause": cid, "key": "MWS-44", "relation": "same"}])
        cause = self.cause(report, "label")
        self.assertEqual((cause["jira"], cause["regression_of"], cause["new"]), ([], ["MWS-44"], False))

    # Council: MWS-520 (restaurant filter buttons) was credited to the unlabelled #tag-filter drop-down.
    def test_a_link_names_the_cause_by_alias_as_well_as_id(self):
        rows = [J.check("2.4.7", "focus-pixel-difference", "/about", "chromium", {"tag": "BUTTON", "text": "Any Terminal"}),
                *[J.check("2.4.7", "focus-pixel-difference", p, "chromium", {"tag": "BUTTON", "text": ""}, template=t)
                  for p, t in (("/", "front"), ("/about", "page"), ("/news/a", "article"))]]
        ticket = J.jira("MWS-520", ["2.4.7", "4.1.2"], ["/about"], "[Restaurants] Filter buttons have no focus indicator or selected state")
        ticket["component"] = "Restaurant filter buttons"
        base = self.reduce([ticket], rows=rows)
        local, site_wide = self.cause(base, title="button 'Any Terminal'"), self.cause(base, title="unnamed button")
        self.assertEqual((local["jira"], site_wide["jira"]), (["MWS-520"], []))
        self.assertTrue(local["aliases"], "a browser-check cause lists its earlier ids")
        links = [{"cause": local["aliases"][0], "key": "MWS-520", "relation": "not_same"},
                 {"cause": site_wide["id"], "key": "MWS-520", "relation": "same"}]
        report = self.reduce([ticket], rows=rows, links=links)
        self.assertEqual((self.cause(report, title="button 'Any Terminal'")["jira"],
                          self.cause(report, title="unnamed button")["jira"]), ([], ["MWS-520"]))
        self.assertTrue(self.cause(report, title="button 'Any Terminal'")["new"])

    def test_unmatched_links_are_reported_not_applied(self):
        tickets = [J.jira("MWS-1", ["4.1.2"], ["/about"], "Field has no label", ["label"])]
        base = self.reduce(tickets, [T.violation("label", "/about")])
        cid = self.cause(base, "label")["id"]
        links = [{"cause": "gone-0000", "key": "MWS-1", "relation": "same"},
                 {"cause": cid, "key": "MWS-777", "relation": "same"},
                 {"cause": cid, "key": "MWS-1", "relation": "maybe"},
                 {"cause": cid, "key": "MWS-1", "relation": "not_same", "by": "Dana"}]
        report = self.reduce(tickets, [T.violation("label", "/about")], links=links)
        self.assertEqual(len(report["jira_links_unmatched"]), 3)
        self.assertIn("gone-0000 MWS-1: no root cause has this id or alias", report["jira_links_unmatched"][0])
        self.assertIn("MWS-777: no ticket with this key", report["jira_links_unmatched"][1])
        self.assertIn("relation must be one of same, not_same", report["jira_links_unmatched"][2])
        self.assertEqual(self.cause(report, "label")["jira"], [])  # the one valid link still applies
        wrapped = self.reduce(tickets, [T.violation("label", "/about")], links={"links": links[3:]})
        self.assertEqual((wrapped["jira_links_unmatched"], self.cause(wrapped, "label")["jira"]), ([], []))


class RunFolder(J.JudgeFixture):
    def test_run_reads_inputs_jira_links_by_default_and_the_flag_overrides_it(self):
        links = [{"cause": "gone-0001", "key": "MWS-1", "relation": "same"}]
        (self.run_dir / "inputs").mkdir()
        (self.run_dir / "inputs" / "jira-links.json").write_text(json.dumps(links))
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            assess.main(["--run", str(self.run_dir)])
        self.assertEqual(len(self.report()["jira_links_unmatched"]), 1)
        self.assertIn("jira link gone-0001 MWS-1", err.getvalue())
        other = self.run_dir / "elsewhere.json"
        other.write_text("[]")
        assess.main(["--run", str(self.run_dir), "--jira-links", str(other)])
        self.assertEqual(self.report()["jira_links_unmatched"], [])
        with self.assertRaises(SystemExit):
            assess.main(["--run", str(self.run_dir), "--jira-links", str(self.run_dir / "none.json")])

    def test_run_json_records_the_links_path_relative_to_the_run(self):
        (self.run_dir / "run.json").write_text(json.dumps({"jira_links": "inputs/jira-links.json", "site": "demo"}))
        self.assertEqual(assess.run_inputs(self.run_dir)["jira_links"], str(self.run_dir.resolve() / "inputs" / "jira-links.json"))

    def test_assess_writes_the_draft_beside_the_report(self):
        text = (self.run_dir / "proposed-jira-issues.md").read_text()
        self.assertTrue(text.startswith("# Proposed Jira issues from run run (draft, not filed)"))


class Draft(Fixture):
    def build(self):
        tickets = [J.jira("MWS-1", ["2.4.4"], ["/"], "[Home] Link has no name", ["link-name"]),
                   closed("MWS-30", ["1.4.3"], ["/about"], "Color Contrast is too low", ["color-contrast"], status="Resolved")]
        violations = [T.violation("label", "/about", impact="Critical", issue="Form <input> Elements Require Labels"),
                      T.violation("link-name", "/"),
                      T.violation("color-contrast", "/about"),
                      T.violation("landmark-unique", "/", guidelines="Best Practice", impact="Moderate")]
        rows = [J.check("2.4.7", "focus-pixel-difference", "/about", "chromium", {"tag": "A", "text": "Privacy | Policy"})]
        proposals = [{"criterion": "2.2.2", "proposed": "fail", "confidence": "high", "rationale": "The banner rotates "
                      "every five seconds. There is no pause control.", "pages": ["/"], "element": "Alert carousel",
                      "evidence": ["checks/evidence/front/page-1280.png"], "jira": [],
                      "confirm_steps": ["Open the home page.", "Look for a pause control."], "severity": "Medium"}]
        report = self.reduce(tickets, violations, rows=rows, proposals=proposals)
        self.render(report)
        return report, jira_findings.convert(tickets)

    def test_sections_hold_causes_with_no_open_match_by_kind(self):
        report, findings = self.build()
        md = jira_draft.render(report, findings, "demo-run")
        head, rest = md.split("## A.", 1)
        a, rest = rest.split("## B.", 1)
        b, rest = rest.split("## C.", 1)
        c, d = rest.split("## D.", 1)
        self.assertIn("(draft, not filed)", head)
        for words in ("Nothing here was sent to Jira", "local DDEV demo", "Reproduce each one"):
            self.assertIn(words, head)
        self.assertIn("Form <input> Elements Require Labels", a)
        self.assertNotIn("link-name", md.replace("axe rule link-name", ""), "an open-matched cause is not proposed")
        self.assertIn("Privacy \\| Policy", b)
        self.assertIn("[Homepage] The banner rotates every five seconds", b)
        self.assertIn("| none saved |", b)
        self.assertIn("Unrated (review suggests Medium)", b)
        self.assertIn("1. Open the home page. 2. Look for a pause control.", b)
        self.assertIn("MWS-30 (Resolved: Color Contrast is too low)", c)
        self.assertIn("Closed issue", c)
        self.assertIn("landmark", d.lower())
        self.assertNotIn("landmark", a + b + c)

    def test_reach_text_is_the_text_of_the_report_claims(self):
        report, findings = self.build()
        label = next(c for c in report["root_causes"] if c["rule"] == "label")
        texts = {c["id"]: c["text"] for c in report["claims"]}
        md = jira_draft.render(report, findings, "demo-run")
        row = next(line for line in md.splitlines() if "Form <input>" in line)
        pages_claim = texts["cause." + label["id"] + ".pages"]
        self.assertIn("| " + pages_claim, row)
        self.assertIn("/about", row)
        self.assertEqual(jira_draft.component(label), "About")
        self.assertEqual(jira_draft.component({"templates_affected": 3}), "Site-wide")
        self.assertEqual(jira_draft.component({"templates_affected": 1, "templates": ["node:article"], "pages": ["/x"]}), "Article")
        self.assertEqual(jira_draft.component({"templates_affected": 1, "templates": ["node:page"],
                                               "pages": ["/a/b-c-d-e-f-g"]}), "B C D E")

    def test_an_empty_run_still_writes_every_section(self):
        report = self.reduce([])
        self.render(report)
        md = jira_draft.render(report, [], "empty")
        self.assertEqual(md.count("None."), 4)


if __name__ == "__main__":
    unittest.main()
