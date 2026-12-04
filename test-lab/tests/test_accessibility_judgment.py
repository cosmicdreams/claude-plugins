"""Tests for the Jira converter, browser-check and contrast grouping, proposals, validation and
the judge.py prepare and apply steps of test-lab:assess-accessibility."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_assess_accessibility as T  # noqa: E402

import assess  # noqa: E402
import issues  # noqa: E402
import jira_findings  # noqa: E402
import judge  # noqa: E402


def check(criterion, check_id, page, browser, evidence, result="fail", template=None, state=None):
    return {"criterion": criterion, "check": check_id, "page": page, "template": template or f"t:{page}",
            "browser": browser, "state": state, "viewport": "1280x800", "result": result,
            "evidence": json.dumps(evidence)}


def jira(key, criteria, pages=(), summary="", rules=(), status="Open", open_=True, relevant=True):
    return {"key": key, "summary": summary, "status": status, "open": open_, "relevant": relevant,
            "criteria": list(criteria), "other_criteria": [], "pages": list(pages), "component": "",
            "detectability": "axe" if rules else "browser-check", "axe_rules": list(rules)}


class JiraConverter(unittest.TestCase):
    def test_keeps_open_relevant_issues_and_never_decides(self):
        rows = [jira("A-1", ["2.4.7"], ["/x", "Homepage"]), jira("A-2", ["1.1.1"], open_=False, status="Done"),
                jira("A-3", [], relevant=False)]
        out = jira_findings.convert(rows, "https://jira/browse/")
        self.assertEqual([f["key"] for f in out], ["A-1"])
        self.assertIs(out[0]["decides"], False)
        self.assertEqual(out[0]["pages"], ["/x"])
        self.assertEqual(out[0]["url"], "https://jira/browse/A-1")
        self.assertEqual(out[0]["source"], "jira")


class Grouping(unittest.TestCase):
    def test_shared_header_button_is_one_cause_across_templates_and_browsers(self):
        rows = [check("2.1.1", "keyboard-button-space", p, b, {"element": "Our Properties"}, template=f"t{p}")
                for p in ("/", "/a", "/b") for b in ("chromium", "webkit")]
        groups = issues.group_checks(rows)
        self.assertEqual(len(groups), 1)
        self.assertEqual(groups[0]["templates_affected"], 3)
        self.assertEqual(groups[0]["browsers"], ["chromium", "webkit"])
        self.assertEqual(groups[0]["instances"], 6)

    def test_run_counters_do_not_split_a_cause(self):
        rows = [check("2.4.7", "focus-pixel-difference", "/", "chromium", {"tag": "A", "id": "325", "text": ""}),
                check("2.4.7", "focus-pixel-difference", "/a", "chromium", {"tag": "A", "id": "41", "text": ""})]
        self.assertEqual(len(issues.group_checks(rows)), 1)

    def test_elements_on_one_template_merge_and_passes_are_ignored(self):
        rows = [check("2.4.7", "focus-pixel-difference", "/news", "chromium", {"tag": "A", "text": f"Story {i}"},
                      template="node:article") for i in "abc"]
        rows.append(check("2.4.7", "focus-pixel-difference", "/news", "chromium", {"tag": "A", "text": "x"},
                          result="pass", template="node:article"))
        groups = issues.group_checks(rows)
        self.assertEqual(len(groups), 1)
        self.assertEqual(groups[0]["subject"], "3 elements on node:article")
        self.assertEqual(groups[0]["instances"], 3)

    def test_contrast_groups_by_selector_and_colour(self):
        def sample(page, bg, ratio, result="fail"):
            return {"page": page, "template": f"t{page}", "browser": "chromium", "criterion": "1.4.3", "text": "About",
                    "ratio": ratio, "threshold": 4.5, "result": result, "crops": [f"evidence/{page}.png"]}
        doc = {"groups": [
            {"criterion": "1.4.3", "kind": "text", "selector": "a.nav-link#x", "foreground": [250, 250, 250],
             "background": [101, 118, 139], "samples": [sample("/", None, 4.45), sample("/a", None, 4.40)]},
            {"criterion": "1.4.3", "kind": "text", "selector": "a.nav-link", "foreground": [250, 250, 250],
             "background": [100, 118, 139], "samples": [sample("/b", None, 4.3), sample("/c", None, 6.0, "pass")]},
            {"criterion": "1.4.11", "kind": "control-border", "selector": "button", "foreground": [1, 1, 1],
             "background": [1, 1, 1], "samples": [sample("/", None, 1.0)]}]}
        groups = issues.group_contrast(doc)
        self.assertEqual(len(groups), 1)
        self.assertEqual(groups[0]["pages_affected"], 3)
        self.assertEqual(groups[0]["min_ratio"], 4.3)


class Proposals(T.Base):
    def contrast(self, criterion="1.4.3", kind="text"):
        return {"groups": [{"criterion": criterion, "kind": kind, "selector": "p", "foreground": [1, 1, 1],
                            "background": [2, 2, 2], "samples": [{"page": "/", "template": "front", "browser": "chromium",
                                                                  "criterion": criterion, "kind": kind, "text": "Hi",
                                                                  "ratio": 3.9, "threshold": 4.5, "result": "fail",
                                                                  "crops": []}]}]}

    def reduce(self, **kw):
        T.make_export(T.TMP.name)
        frog = T.frog_inputs.load(T.TMP.name)
        report = assess.reduce(frog, T.pages_doc(), kw.pop("checks", []), kw.pop("findings", []),
                               kw.pop("manual", {}), **kw)
        return report, {r["id"]: r for r in report["criteria"]}

    def test_text_contrast_fails_and_border_readings_are_leads(self):
        _, rows = self.reduce(contrast=self.contrast())
        self.assertEqual(rows["1.4.3"]["status"], "not_compliant")
        _, rows = self.reduce(contrast=self.contrast("1.4.11", "control-border"))
        self.assertEqual(rows["1.4.11"]["status"], "needs_manual_check")
        self.assertIn("control-border", rows["1.4.11"]["evidence"])

    def test_jira_findings_are_shown_but_never_decide(self):
        f = jira_findings.convert([jira("MWS-1", ["2.4.2"], ["/about"], "[Global] titles")])
        report, rows = self.reduce(findings=f)
        self.assertEqual(rows["2.4.2"]["status"], "needs_manual_check")
        self.assertEqual(rows["2.4.2"]["findings"][0]["key"], "MWS-1")
        self.assertEqual(report["validation"]["known"], 1)
        self.assertEqual(report["validation"]["found"], 0)

    def test_proposal_is_its_own_status_and_never_compliant(self):
        props = [{"criterion": "2.4.2", "proposed": "pass", "confidence": "high", "rationale": "Titles name pages.",
                  "confirm_steps": ["Read titles"]},
                 {"criterion": "1.3.3", "proposed": "undecided", "confidence": "low", "rationale": "No evidence."},
                 {"criterion": "9.9.9", "proposed": "pass", "confidence": "high", "rationale": "bad"}]
        report, rows = self.reduce(proposals=props)
        self.assertEqual(rows["2.4.2"]["status"], "proposed")
        self.assertEqual(rows["2.4.2"]["manual_steps"], "Read titles")
        self.assertEqual(rows["1.3.3"]["status"], "needs_manual_check")
        self.assertIn("Review could not decide", rows["1.3.3"]["evidence"])
        self.assertEqual(report["score"]["verdict"], "Conformance not established")
        self.assertEqual(report["summary"]["proposed"], 1)

    def test_person_confirms_or_overrides_a_proposal(self):
        props = [{"criterion": "2.4.2", "proposed": "pass", "confidence": "high", "rationale": "ok", "confirm_steps": ["x"]}]
        manual = {"reviews": [{"confirms": "2.4.2", "reviewer": "R", "date": "2026-12-04"}]}
        _, rows = self.reduce(proposals=props, manual=manual)
        self.assertEqual(rows["2.4.2"]["status"], "compliant")
        manual = {"reviews": [{"criterion": "2.4.2", "verdict": "fail", "reviewer": "R", "date": "2026-12-04"}]}
        _, rows = self.reduce(proposals=props, manual=manual)
        self.assertEqual(rows["2.4.2"]["status"], "not_compliant")

    def test_automated_failure_outranks_a_proposal(self):
        props = [{"criterion": "1.4.3", "proposed": "pass", "confidence": "high", "rationale": "ok", "confirm_steps": ["x"]}]
        _, rows = self.reduce(proposals=props, contrast=self.contrast())
        self.assertEqual(rows["1.4.3"]["status"], "not_compliant")

    def test_confident_review_fail_is_a_root_cause_awaiting_confirmation(self):
        props = [{"criterion": "1.4.13", "proposed": "fail", "confidence": "high", "rationale": "Menu cannot be dismissed.",
                  "pages": ["/about"], "element": "Header dropdown", "jira": ["MWS-9"], "confirm_steps": ["Press Escape"]},
                 {"criterion": "2.2.2", "proposed": "fail", "confidence": "medium", "rationale": "Maybe.",
                  "pages": ["/"], "element": "Carousel", "confirm_steps": ["Watch it"]}]
        f = jira_findings.convert([jira("MWS-9", ["1.4.13"], ["/about"])])
        report, _ = self.reduce(proposals=props, findings=f)
        review = [c for c in report["root_causes"] if c["source"] == "review"]
        self.assertEqual([c["rule"] for c in review], ["1.4.13"])
        self.assertEqual(review[0]["label"], "Found by review, awaiting confirmation")
        self.assertEqual(review[0]["jira"], ["MWS-9"])
        self.assertEqual(report["validation"]["found"], 1)

    def test_header_check_matches_global_ticket_and_unrelated_ticket_stays_unmatched(self):
        rows = [check("2.1.1", "keyboard-button-space", p, b, {"element": "Our Properties"},
                      template=t) for p, t in (("/", "front"), ("/news/a", "node:article"), ("/about", "node:page"))
                for b in ("chromium", "firefox", "webkit")]
        f = jira_findings.convert([
            jira("MWS-503", ["2.1.1"], ["/elsewhere"], "[Global Header] Nav dropdown toggles ignore Space"),
            jira("MWS-600", ["2.1.1"], ["/about"], "[Map] Hotspots ignore arrow keys")])
        report, _ = self.reduce(checks=rows, findings=f)
        cause = [c for c in report["root_causes"] if c["source"] == "browser"][0]
        self.assertEqual(cause["jira"], ["MWS-503"])
        self.assertFalse(cause["new"])
        v = report["validation"]
        self.assertEqual((v["found"], v["known"]), (1, 2))
        self.assertEqual(v["per_criterion"]["2.1.1"]["missed"], 1)

    def test_precision_sample_is_reported(self):
        precision = [{"id": "x", "verdict": "true_positive"}, {"id": "y", "verdict": "false_positive"},
                     {"id": "z", "verdict": "uncertain"}]
        f = jira_findings.convert([jira("MWS-1", ["2.4.2"])])
        report, _ = self.reduce(findings=f, precision=precision)
        ps = report["validation"]["precision_sample"]
        self.assertEqual((ps["size"], ps["precision"], ps["uncertain"]), (3, 0.5, 1))

    def test_report_renders_proposed_status_without_a_percentage(self):
        props = [{"criterion": "2.4.2", "proposed": "pass", "confidence": "high", "rationale": "Titles name pages.",
                  "confirm_steps": ["Read titles"]}]
        f = jira_findings.convert([jira("MWS-1", ["2.4.2"])])
        report, _ = self.reduce(proposals=props, findings=f, contrast=self.contrast())
        report.update(site="www.example.org", run_date="2026-12-04", baseline="local DDEV demo, commit abc",
                      meta={"commit": "abc"})
        page = assess.render(report, (Path(assess.__file__).parent.parent / "template" / "accessibility-report.html").read_text())
        self.assertIn("Local copy of www.example.org", page)
        self.assertIn("Commit abc", page)
        self.assertIn("Proposed pass", page)
        self.assertIn("mark--proposed", page)
        self.assertIn("Checked against known issues", page)
        self.assertNotIn("%</", page)
        self.assertNotIn("one page from each", page)


class JudgeSteps(T.Base):
    def setUp(self):
        super().setUp()
        root = Path(T.TMP.name)
        T.make_export(root)
        self.run_dir = root / "run"
        checks = self.run_dir / "checks"
        folder = checks / "evidence" / "front" / "1-0" / "chromium"
        folder.mkdir(parents=True)
        (folder / "evidence.json").write_text(json.dumps({"title": "Home | Demo", "h1": [{"text": "Home"}]}))
        (folder / "page-1280.png").write_bytes(b"png")
        (checks / "checks.json").write_text(json.dumps(T.check_rows("1.3.4")))
        (checks / "run-meta.json").write_text(json.dumps({"coverage": [
            {"page": "/", "template": "front", "browser": "chromium", "state": None, "evidence": "captured",
             "folder": "evidence/front/1-0/chromium"}], "pages": [], "crashes": []}))
        pages = root / "pages.json"
        pages.write_text(json.dumps(T.pages_doc()))
        findings = root / "findings.json"
        findings.write_text(json.dumps(jira_findings.convert([jira("MWS-1", ["2.4.2"], ["/about"], "Titles")])))
        args = ["--frog", str(root), "--pages", str(pages), "--checks", str(checks), "--out", str(self.run_dir),
                "--site", "demo", "--run-date", "2026-12-04", "--findings", str(findings)]
        (self.run_dir / "assess-args.json").write_text(json.dumps(args))
        assess.main(args)

    def test_prepare_writes_a_packet_per_undecided_criterion(self):
        todo = judge.prepare(self.run_dir)
        report = json.loads((self.run_dir / "report.json").read_text())
        undecided = [r["id"] for r in report["criteria"] if r["status"] == "needs_manual_check"]
        self.assertEqual(sorted(r["id"] for r in todo), sorted(undecided))
        text = (self.run_dir / "judgment" / "2.4.2.md").read_text()
        for part in ("**Intent.**", "**Decision rule.**", "MWS-1", "evidence/front/1-0/chromium", "Home | Demo",
                     "## Every crawled page", '"confirm_steps"'):
            self.assertIn(part, text)
        self.assertFalse((self.run_dir / "judgment" / "4.1.1.md").exists())
        self.assertTrue((self.run_dir / "judgment" / "precision-sample.md").exists())

    def test_apply_merges_valid_proposals_and_rejects_bad_ones(self):
        judge.prepare(self.run_dir)
        good = [{"criterion": "2.4.2", "proposed": "pass", "confidence": "high", "rationale": "Titles name pages.",
                 "evidence": ["checks/evidence/front/1-0/chromium/page-1280.png"], "pages": ["/"],
                 "confirm_steps": ["Read each title"]}]
        path = self.run_dir / "judgment" / "proposals.json"
        path.write_text(json.dumps(good))
        judge.apply(self.run_dir)
        rows = {r["id"]: r for r in json.loads((self.run_dir / "report.json").read_text())["criteria"]}
        self.assertEqual(rows["2.4.2"]["status"], "proposed")
        for bad in ([{**good[0], "criterion": "4.1.1"}], [{**good[0], "evidence": ["missing.png"]}],
                    [{**good[0], "confirm_steps": []}], good + good):
            path.write_text(json.dumps(bad))
            with self.assertRaises(SystemExit):
                judge.apply(self.run_dir)


if __name__ == "__main__":
    unittest.main()
