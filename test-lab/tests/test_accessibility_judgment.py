"""Tests for the Jira converter, browser-check and contrast grouping, proposals, validation and
the judge.py prepare and apply steps of test-lab:assess-accessibility."""
import contextlib
import hashlib
import io
import json
import shutil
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
import run_assessment  # noqa: E402


def check(criterion, check_id, page, browser, evidence, result="fail", template=None, state=None):
    return {"criterion": criterion, "check": check_id, "page": page, "template": template or f"t:{page}",
            "browser": browser, "state": state, "viewport": "1280x800", "result": result,
            "evidence": json.dumps(evidence)}


def jira(key, criteria, pages=(), summary="", rules=(), status="Open", open_=True, relevant=True):
    return {"key": key, "summary": summary, "status": status, "open": open_, "relevant": relevant,
            "criteria": list(criteria), "other_criteria": [], "pages": list(pages), "component": "",
            "detectability": "axe" if rules else "browser-check", "axe_rules": list(rules)}


class JiraConverter(unittest.TestCase):
    def test_keeps_relevant_issues_with_closed_ones_marked_and_never_decides(self):
        rows = [jira("A-1", ["2.4.7"], ["/x", "Homepage"]), jira("A-2", ["1.1.1"], open_=False, status="Done"),
                jira("A-3", [], relevant=False)]
        out = jira_findings.convert(rows, "https://jira/browse/")
        self.assertEqual([f["key"] for f in out], ["A-1", "A-2"])
        self.assertEqual([assess.is_open(f) for f in out], [True, False])
        out = out[:1]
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
        rows = [check("2.1.1", "keyboard-widget-activation", p, b, {"element": "Our Properties"},
                      template=t) for p, t in (("/", "front"), ("/news/a", "node:article"), ("/about", "node:page"))
                for b in ("chromium", "firefox", "webkit")]
        f = jira_findings.convert([
            jira("MWS-503", ["2.1.1"], ["/elsewhere"], "[Global Header] Nav dropdown toggles ignore Enter"),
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


class CouncilFixes(Proposals):
    """Round-1 council blockers: only confirmed evidence fails, false positives are set aside,
    severity follows the evidence, and validation states its limits."""

    def axe_report(self, violations, **kw):
        T.make_export(T.TMP.name, violations)
        frog = T.frog_inputs.load(T.TMP.name)
        report = assess.reduce(frog, T.pages_doc(), kw.pop("checks", []), kw.pop("findings", []),
                               kw.pop("manual", {}), **kw)
        return report, {r["id"]: r for r in report["criteria"]}

    def test_space_only_button_is_a_lead_never_a_failure(self):
        rows = [check("4.1.2", "keyboard-button-space", "/", b, {"element": "Contact", "spaceOnly": True},
                      result="inconclusive") for b in ("chromium", "webkit")]
        rows += [check("2.1.1", "keyboard-button-space", "/about", "firefox", {"element": "Old row"})]
        report, out = self.reduce(checks=rows)
        self.assertFalse([c for c in report["root_causes"] if c["rule"] == "keyboard-button-space"])
        self.assertEqual(out["2.1.1"]["status"], "needs_manual_check")
        self.assertIn("respond to Enter but not Space", out["4.1.2"]["evidence"])

    def test_one_trap_is_one_cause_under_one_criterion(self):
        rows = [check("2.1.2", "tab-traversal-exit", "/", "firefox", {"direction": "backward", "trap": {"tag": "INPUT"}})]
        report, out = self.reduce(checks=rows)
        causes = [c for c in report["root_causes"] if c["source"] == "browser"]
        self.assertEqual([c["criteria"] for c in causes], [["2.1.2"]])
        self.assertEqual(out["2.1.1"]["status"], "needs_manual_check")

    def test_false_positives_are_suppressed_from_causes_and_criteria(self):
        v = [T.violation("aria-roles", "/about", guidelines="WCAG 2.0 A 4.1.2", impact="Critical")]
        report, out = self.axe_report(v)
        cid = next(c["id"] for c in report["root_causes"] if c["rule"] == "aria-roles")
        self.assertEqual(out["4.1.2"]["status"], "not_compliant")
        manual = {"suppress": [{"id": cid, "reason": "Pagination ellipsis is not a widget", "reviewer": "R"}]}
        report, out = self.axe_report(v, manual=manual)
        self.assertNotIn(cid, [c["id"] for c in report["root_causes"]])
        self.assertEqual(report["suppressed_causes"][0]["reason"], "Pagination ellipsis is not a widget")
        self.assertEqual(out["4.1.2"]["status"], "needs_manual_check")
        precision = [{"id": cid, "verdict": "false_positive", "note": "ellipsis", "classified_by": "model"}]
        report, out = self.axe_report(v, precision=precision)
        self.assertEqual(out["4.1.2"]["status"], "needs_manual_check")
        report.update(site="x", run_date="2026-12-04", baseline="local DDEV demo", meta={})
        page = assess.render(report, (Path(assess.__file__).parent.parent / "template" / "accessibility-report.html").read_text())
        self.assertIn("Set aside as false positives", page)
        self.assertIn("not confirmed by a person", page)
        report, _ = self.axe_report(v, manual={"suppress": [{"id": "axe-gone-1", "reason": "x"}]})
        self.assertEqual(report["suppress_unmatched"], ["axe-gone-1"])

    def test_severity_follows_axe_impact_contrast_margin_and_confirmation(self):
        report, _ = self.axe_report([T.violation("color-contrast", "/", impact="Serious"),
                                     T.violation("image-alt", "/about", impact="Critical"),
                                     T.violation("list", "/news/a", impact="Moderate")])
        sev = {c["rule"]: c["severity"] for c in report["root_causes"]}
        self.assertEqual((sev["color-contrast"], sev["image-alt"], sev["list"]), ("High", "Critical", "Medium"))
        doc = self.contrast()
        doc["groups"][0]["samples"][0]["ratio"] = 2.4
        doc["groups"].append({**doc["groups"][0], "selector": "h5", "samples": [{**doc["groups"][0]["samples"][0], "ratio": 4.1}]})
        props = [{"criterion": "1.4.13", "proposed": "fail", "confidence": "high", "rationale": "Menu stays.",
                  "pages": ["/"], "element": "Menu", "confirm_steps": ["x"], "severity": "High"}]
        rows = [check("2.4.7", "focus-pixel-difference", "/", "chromium", {"tag": "A", "text": "Home"})]
        report, out = self.reduce(contrast=doc, proposals=props, checks=rows)
        sev = [(c["source"], c["severity"]) for c in report["root_causes"]]
        self.assertEqual(sorted(v for src, v in sev if src == "contrast"), ["High", "Medium"])
        self.assertEqual({v for src, v in sev if src in ("browser", "review")}, {"Unrated"})
        self.assertEqual(out["1.4.3"]["severity"], "High")

    def test_same_element_targets_and_widget_rules_are_one_cause(self):
        v = [T.violation("color-contrast", "/about"), T.violation("color-contrast", "/about"),
             T.violation("aria-required-children", "/"), T.violation("aria-required-children", "/about"),
             T.violation("aria-required-parent", "/"), T.violation("aria-required-parent", "/about")]
        v[0]["Location"] = ".flight-status-delayed > .col-scheduled > .scheduled-time"
        v[1]["Location"] = ".flight-status-early > .col-scheduled > .scheduled-time"
        report, _ = self.axe_report(v)
        rules = sorted(tuple(c.get("rules") or [c["rule"]]) for c in report["root_causes"] if c["source"] == "axe")
        self.assertEqual(rules, [("aria-required-children", "aria-required-parent"), ("color-contrast",)])

    def test_pages_and_states_are_counted_separately(self):
        rows = [check("2.4.7", "focus-pixel-difference", p, "chromium", {"tag": "A", "text": "Home"}, template="t", state=st)
                for p, st in (("/", None), ("/", "menu open"), ("/shops", "filter applied"))]
        rows += [check("2.4.7", "focus-pixel-difference", "/news/a", "chromium", {"tag": "A", "text": "Home"}, template="u")]
        g = issues.group_checks(rows)[0]
        self.assertEqual((g["pages_affected"], g["states_affected"]), (2, 2))

    def test_validation_is_a_match_count_and_skips_parsing(self):
        f = jira_findings.convert([jira("MWS-505", ["1.3.1", "4.1.1"], ["/about"], "Markup")])
        precision = [{"id": "x", "verdict": "true_positive", "classified_by": "model", "source": "axe"},
                     {"id": "y", "verdict": "uncertain", "classified_by": "model", "source": "<img src=x>"}]
        report, _ = self.reduce(findings=f, precision=precision)
        v = report["validation"]
        self.assertNotIn("recall", v)
        self.assertFalse(v["independent"])
        self.assertNotIn("4.1.1", v["per_criterion"])
        self.assertIn("1.3.1", v["per_criterion"])
        self.assertEqual(v["precision_sample"]["classified_by"], ["model"])
        report.update(site="x", run_date="2026-12-04", baseline="local DDEV demo", meta={})
        page = assess.render(report, (Path(assess.__file__).parent.parent / "template" / "accessibility-report.html").read_text())
        self.assertIn("matched 0 of 1 open Jira", page)
        self.assertIn("not the recall of an independent test", page)
        self.assertIn("A model classified a sample of 2", page)
        self.assertNotIn("<img src=x>", page)
        self.assertIn("not confirmed by a person", page)
        self.assertNotIn("recall)", page)

    def test_first_screen_states_the_assessment_and_top_barriers(self):
        rows = [check("2.4.7", "focus-pixel-difference", "/", "chromium", {"tag": "A", "text": "Home"})]
        props = [{"criterion": "2.4.2", "proposed": "pass", "confidence": "high", "rationale": "Titles name pages.",
                  "confirm_steps": ["Read titles"]}]
        report, _ = self.reduce(contrast=self.contrast(), checks=rows, proposals=props)
        report.update(site="x", run_date="2026-12-04", baseline="local DDEV demo", meta={})
        report["coverage"]["timeouts"] = [{"browser": "chromium", "count": 2, "items": [],
                                           "completed_in": ["firefox", "webkit"]}]
        report["coverage"]["crashes"] = 0
        page = assess.render(report, (Path(assess.__file__).parent.parent / "template" / "accessibility-report.html").read_text())
        self.assertIn("Assessment incomplete: 1 confirmed failing, 1 proposed failing, 36 unassessed", page)
        self.assertIn("<strong>1</strong> proposed pass", page)
        self.assertNotIn(" of 50 met", page)
        self.assertIn("Top confirmed barriers", page)
        self.assertLess(page.index("Top confirmed barriers"), page.index("All 50 criteria at a glance"))
        self.assertIn("Next: a person confirms or overrides", page)
        self.assertIn("proposed fail", page)
        self.assertIn("met by definition under the 2023 errata", page)
        self.assertIn("Unrated until", page)
        self.assertIn("0 browser crashes; 2 Chromium timeouts (the same pages completed in Firefox and WebKit)", page)

    def test_timeouts_are_counted_with_the_browsers_that_completed_them(self):
        T.make_export(T.TMP.name)
        frog = T.frog_inputs.load(T.TMP.name)
        meta = {"coverage": [{"page": "/", "state": None, "browser": "chromium", "evidence": "page.goto: Timeout 12000ms exceeded."},
                             {"page": "/", "state": None, "browser": "firefox", "evidence": "captured"},
                             {"page": "/", "state": None, "browser": "webkit", "evidence": "captured"}], "crashes": []}
        extra = assess.coverage_extras(frog, {}, meta)
        self.assertEqual(extra["timeouts"], [{"browser": "chromium", "count": 1, "items": [{"page": "/", "state": None}],
                                              "completed_in": ["firefox", "webkit"]}])

    def test_precision_sample_is_stratified_by_source(self):
        causes = ([{"id": f"axe-{i}", "source": "axe", "severity": "High"} for i in range(30)]
                  + [{"id": f"check-{i}", "source": "browser", "severity": "Unrated"} for i in range(60)]
                  + [{"id": f"contrast-{i}", "source": "contrast", "severity": "Medium"} for i in range(9)]
                  + [{"id": "review-1.1.1", "source": "review", "severity": "Unrated"}])
        picked = judge.precision_sample({"root_causes": causes})
        mix = {s: sum(c["source"] == s for c in picked) for s in judge.SOURCES}
        self.assertEqual(len(picked), 20)
        self.assertEqual(mix, {"axe": 6, "contrast": 1, "browser": 12, "review": 1})


class StableIds(Proposals):
    """A browser cause is identified by its check and element, not by the templates a run sampled."""

    def rows(self, reach, text="Home"):
        return [check("2.4.7", "focus-pixel-difference", page, "chromium", {"tag": "A", "text": text}, template=t)
                for page, t in reach]

    def causes(self, report):
        return [c for c in report["root_causes"] if c["source"] == "browser"]

    def test_id_survives_a_change_of_template_set(self):
        few, _ = self.reduce(checks=self.rows([("/", "t1"), ("/about", "t2")]))
        many, _ = self.reduce(checks=self.rows([("/", "t1"), ("/about", "t2"), ("/news/a", "t3")]))
        (a,), (b,) = self.causes(few), self.causes(many)
        self.assertEqual(a["id"], b["id"])
        self.assertEqual((a["templates_affected"], b["templates_affected"]), (2, 3))
        self.assertNotEqual(a["aliases"], b["aliases"])  # the old ids, which did depend on the templates
        self.assertNotIn(a["id"], a["aliases"])

    def test_run_counters_in_the_element_name_do_not_change_the_id(self):
        a, _ = self.reduce(checks=self.rows([("/", "t1"), ("/about", "t2")], "See All Alerts 9"))
        b, _ = self.reduce(checks=self.rows([("/", "t1"), ("/about", "t2")], "See All Alerts 12"))
        self.assertEqual(self.causes(a)[0]["id"], self.causes(b)[0]["id"])

    def test_suppress_notes_and_precision_match_on_id_or_alias(self):
        rows = self.rows([("/", "t1"), ("/about", "t2")])
        base, _ = self.reduce(checks=rows)
        (c,) = self.causes(base)
        for ref in (c["id"], c["aliases"][0]):
            report, _ = self.reduce(checks=rows, manual={"suppress": [{"id": ref, "reason": "r"}]})
            self.assertEqual(self.causes(report), [])
            self.assertEqual([s["id"] for s in report["suppressed_causes"]], [c["id"]])
            self.assertEqual(report["suppress_unmatched"], [])
            report, _ = self.reduce(checks=rows, manual={"notes": [{"id": ref, "note": "why"}]})
            self.assertEqual(self.causes(report)[0]["note"]["note"], "why")
            report, _ = self.reduce(checks=rows, precision=[{"id": ref, "verdict": "false_positive"}])
            self.assertEqual(self.causes(report), [])
            self.assertEqual(report["suppress_unmatched"], [])
        report, _ = self.reduce(checks=rows, manual={"suppress": [{"id": "check-gone-00000000"}]})
        self.assertEqual(report["suppress_unmatched"], ["check-gone-00000000"])
        self.assertEqual(len(self.causes(report)), 1)

    def test_ids_stay_unique_and_do_not_depend_on_row_order(self):
        # Two elements whose names differ only in a counter share a fingerprint on purpose.
        rows = self.rows([("/", "t1"), ("/about", "t2")], "Item 1") + self.rows([("/", "t1"), ("/about", "t2")], "Item 2")
        one, _ = self.reduce(checks=rows)
        two, _ = self.reduce(checks=list(reversed(rows)))
        ids = lambda r: {c["title"]: c["id"] for c in self.causes(r)}
        self.assertEqual(len(ids(one)), 2)
        self.assertEqual(len(set(ids(one).values())), 2)
        self.assertEqual(ids(one), ids(two))


class JudgeFixture(T.Base):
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

    GOOD = [{"criterion": "2.4.2", "proposed": "pass", "confidence": "high", "rationale": "Titles name pages.",
             "evidence": ["checks/evidence/front/1-0/chromium/page-1280.png"], "pages": ["/"],
             "confirm_steps": ["Read each title"]}]

    def apply_good(self, usage=True):
        judge.prepare(self.run_dir)
        (self.run_dir / "judgment" / "proposals.json").write_text(json.dumps(self.GOOD))
        if usage:
            (self.run_dir / "judgment" / "usage.json").write_text(json.dumps(GOOD_USAGE))
        judge.apply(self.run_dir)

    def report(self, run=None):
        return json.loads(((run or self.run_dir) / "report.json").read_text())


GOOD_USAGE = {"model": "claude-opus-5-5", "effort": "high", "input_tokens": 120000, "output_tokens": 30500,
              "wall_seconds": 754, "classified_by": "model"}


class JudgeSteps(JudgeFixture):
    def test_automated_proposals_get_no_packet_and_reject_review_proposals(self):
        checks = self.run_dir / "checks" / "checks.json"
        checks.write_text(json.dumps(T.check_rows("1.3.4") + [check("2.4.7", "focus-pixel-difference", "/", "chromium",
                                                                     {"tag": "A", "text": "Home"})]))
        assess.main(json.loads((self.run_dir / "assess-args.json").read_text()))
        todo = judge.prepare(self.run_dir)
        self.assertNotIn("2.4.7", [r["id"] for r in todo])
        self.assertFalse((self.run_dir / "judgment" / "2.4.7.md").exists())
        (self.run_dir / "judgment" / "proposals.json").write_text(json.dumps([
            {"criterion": "2.4.7", "proposed": "pass", "confidence": "high", "rationale": "x", "confirm_steps": ["x"]}]))
        with self.assertRaises(SystemExit):
            judge.apply(self.run_dir)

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


class RoundTwoCounts(T.Base):
    """Council round 2: distinct pages, advice items, component-aware Jira matching, run-data tokens."""

    def frog(self, violations=(), incomplete=(), extra_pages=None):
        saved = dict(T.PAGES)
        T.PAGES.update(extra_pages or {})
        try:
            T.make_export(T.TMP.name, violations, incomplete)
            return T.frog_inputs.load(T.TMP.name), T.pages_doc()
        finally:
            T.PAGES.clear()
            T.PAGES.update(saved)

    def page(self, report):
        report.update(site="x", run_date="2026-12-04", baseline="local DDEV demo", meta={})
        return assess.render(report, (Path(assess.__file__).parent.parent / "template" / "accessibility-report.html").read_text())

    def test_query_string_variants_collapse_to_one_page(self):
        self.assertEqual(assess.page_reach(["/a", "/a?sort=name", "/a?tag=24-Hour", "/b", "/b"]), (2, 2))
        self.assertEqual(assess.page_reach(["/c?page=1"]), (1, 1))
        self.assertEqual(assess.pages_phrase(["/c", "/c?x=1"]), "1 page, with 1 filter, sort or search variant")
        self.assertEqual(assess.pages_phrase(["/c"]), "1 page")

    def test_causes_and_criterion_rows_count_distinct_pages_with_variants_apart(self):
        extra = {"/about?sort=asc": ("page-node-type-page", 2), "/about?tag=24-Hour": ("page-node-type-page", 2)}
        frog, pages = self.frog([T.violation("label", p, impact="Critical")
                                 for p in ("/about", "/about?sort=asc", "/about?tag=24-Hour")], extra_pages=extra)
        report = assess.reduce(frog, pages, [], [], {})
        cause = next(c for c in report["root_causes"] if c["rule"] == "label")
        self.assertEqual((cause["pages_affected"], cause["variants_affected"]), (1, 2))
        self.assertIn("1 page, with 2 filter, sort or search variants", assess.reach_of(cause))
        row = {r["id"]: r for r in report["criteria"]}["4.1.2"]
        self.assertEqual((row["pages_affected"], row["variants_affected"]), (1, 2))
        self.assertIn("on 1 page, with 2 filter, sort or search variants", row["evidence"])
        self.assertEqual(report["coverage"]["distinct_pages_crawled"], 4)
        self.assertIn("1 of 4 + 2 variants", self.page(report))

    def test_best_practice_rules_are_advice_outside_the_confirmed_total(self):
        frog, pages = self.frog([T.violation("label", "/about"),
                                 T.violation("landmark-unique", "/", guidelines="Best Practice", impact="Moderate")])
        report = assess.reduce(frog, pages, [], [], {})
        advice = next(c for c in report["root_causes"] if c["rule"] == "landmark-unique")
        self.assertEqual((advice["severity"], advice["label"]), ("Low", assess.ADVICE))
        page = self.page(report)
        self.assertIn("1 confirmed WCAG root cause, 0 awaiting confirmation, and 1 advice item", page)
        self.assertIn("Advice, not a WCAG failure", page)

    def test_next_step_is_on_the_first_screen(self):
        frog, pages = self.frog([T.violation("label", "/about")])
        page = self.page(assess.reduce(frog, pages, [], [], {}))
        self.assertLess(page.index("Next: a person confirms"), page.index("Coverage:"))
        self.assertLess(page.index("Next: a person confirms"), page.index("Top confirmed barriers"))

    def test_use_of_colour_rule_has_a_plain_consequence(self):
        frog, pages = self.frog([T.violation("link-in-text-block", "/about", issue="Links Must Be Distinguishable")])
        cause = next(c for c in assess.reduce(frog, pages, [], [], {})["root_causes"] if c["rule"] == "link-in-text-block")
        self.assertNotEqual(cause["consequence"], cause["title"])
        self.assertIn("colour", cause["consequence"])

    def test_ticket_naming_another_element_of_a_broad_rule_is_not_matched(self):
        times = T.violation("color-contrast", "/about")
        times["Location on Page"] = ".flight-status-delayed.flight-table-row > .col-scheduled > .scheduled-time"
        badge = T.violation("color-contrast", "/about")
        badge["Location on Page"] = ".flight-table-row > .col-terminal > .terminal-block-wrapper-C > .gate-number"
        tabs = T.violation("aria-required-children", "/")
        tabs["Location on Page"] = "#pills-tab"
        frog, pages = self.frog([times, tabs], [badge])
        rows = [jira("MWS-516", ["1.4.3"], ["/about"], "[Flight Status] Flight times fail contrast", ["color-contrast"]),
                jira("MWS-525", ["1.4.3"], ["/about"], "[Flight Status] Terminal C badge fails contrast", ["color-contrast"]),
                jira("MWS-379", ["1.3.1"], ["/"], "[Homepage] ARIA roles must contain children", ["aria-required-children"])]
        for row, component in zip(rows, ("Flight status time text", "Terminal C badge", "Homepage tab list")):
            row["component"] = component
        report = assess.reduce(frog, pages, [], jira_findings.convert(rows), {})
        jira_of = {c["rule"]: c["jira"] for c in report["root_causes"]}
        self.assertEqual(jira_of["color-contrast"], ["MWS-516"])
        self.assertEqual(jira_of["aria-required-children"], ["MWS-379"])
        self.assertEqual(report["validation"]["found"], 2)

    def test_proposal_counts_come_from_run_data(self):
        rows = [check("1.3.4", "phone-orientation", p, b, {}, result="pass", state=st)
                for p, st in (("/", None), ("/", "menu open"), ("/a", None)) for b in ("chromium", "firefox")]
        rows.append(check("2.5.3", "visible-label-in-name", "/", "webkit", {}, result="inconclusive"))
        timeouts = [{"browser": "chromium", "count": 1, "items": [], "completed_in": ["firefox", "webkit"]}]
        text = ("{{rows:phone-orientation:pass}} passes across {{combos:phone-orientation}} combinations on "
                "{{pages:phone-orientation}} pages; {{rows:visible-label-in-name:inconclusive:webkit}} WebKit; {{timeouts}}.")
        self.assertEqual(assess.run_counts(text, rows, timeouts),
                         "6 passes across 3 combinations on 2 pages; 1 WebKit; "
                         "1 Chromium timeout (the same pages completed in Firefox and WebKit).")
        self.assertEqual(assess.run_counts("{{timeouts}}", rows, []), "no browser timeouts")
        self.assertEqual(assess.token_problems(text), [])
        self.assertEqual(assess.token_problems("{{rows:phone-orientation}} {{bogus:x}} {{pages"),
                         ["{{rows:phone-orientation}}", "{{bogus:x}}", "an unclosed {{"])
        bad = [{"criterion": "1.3.4", "proposed": "pass", "confidence": "high", "rationale": "{{passes}}",
                "confirm_steps": ["x"]}]
        self.assertTrue(judge.check_proposals(bad, Path(T.TMP.name), None))


class RoundThreeWording(T.Base):
    """Council round 3: distinct pages against URLs, per-rule counts, a qualified widget consequence,
    element-type-aware Jira matching, and notes that follow the run data."""

    frog = RoundTwoCounts.frog
    page = RoundTwoCounts.page

    def widget(self):
        v = []
        for page in ("/", "/about"):
            kids = T.violation("aria-required-children", page)
            kids["Location on Page"] = "#pills-tab"
            v.append(kids)
            for _ in range(2):
                parent = T.violation("aria-required-parent", page)
                parent["Location on Page"] = "#pills-tab > li > a"
                roles = T.violation("aria-roles", page, impact="Serious")
                roles["Location on Page"] = '.nav-item[role="pagination"]'
                v += [parent, roles]
        return v

    def test_crawl_wording_says_distinct_pages_and_urls(self):
        self.assertEqual(assess.crawl_phrase(784, 705),
                         "705 distinct pages (784 URLs, including filter, sort and search variants)")
        self.assertEqual(assess.crawl_phrase(4, 4), "4 pages")
        extra = {"/about?sort=asc": ("page-node-type-page", 2), "/about?tag=x": ("page-node-type-page", 2)}
        frog, pages = self.frog([T.violation("label", "/about")], extra_pages=extra)
        page = self.page(assess.reduce(frog, pages, [], [], {}))
        self.assertIn("<strong>4</strong> distinct pages (6 URLs, including filter, sort and search variants) scanned", page)
        self.assertIn("rendered 4 distinct pages (6 URLs, including filter, sort and search variants) with JavaScript", page)
        self.assertNotIn("6 discovered pages", page)

    def test_merged_widget_rules_keep_their_own_counts(self):
        frog, pages = self.frog(self.widget())
        report = assess.reduce(frog, pages, [], [], {})
        cause = next(c for c in report["root_causes"] if c["source"] == "axe")
        self.assertEqual(cause["instances"], 10)
        self.assertEqual({r: v["instances"] for r, v in cause["per_rule"].items()},
                         {"aria-required-children": 2, "aria-required-parent": 4, "aria-roles": 4})
        self.assertEqual(cause["consequence"], assess.C.CONSEQUENCE_WIDGET_WRAPPER)
        rows = {r["id"]: r for r in report["criteria"]}
        self.assertIn("aria-required-children: 2 instances", rows["1.3.1"]["evidence"])
        self.assertIn("aria-required-parent: 4 instances", rows["1.3.1"]["evidence"])
        self.assertNotIn("aria-roles", rows["1.3.1"]["evidence"])
        self.assertIn("aria-roles: 4 instances", rows["4.1.2"]["evidence"])
        self.assertNotIn("10 instances", rows["1.3.1"]["evidence"] + rows["4.1.2"]["evidence"])

    def test_widget_cause_says_what_the_accessibility_tree_still_shows(self):
        frog, pages = self.frog(self.widget())
        rows = [check("4.1.2", "control-name-role-state", "/", b, {"snapshot": f'- tab "{name}"' + (" [selected]" if name == "A" else "")},
                      result="pass", template="front") for b in ("chromium", "firefox") for name in "ABC"]
        cause = next(c for c in assess.reduce(frog, pages, rows, [], {})["root_causes"] if c["source"] == "axe")
        self.assertIn("may announce", cause["consequence"])
        self.assertIn("Playwright's ARIA snapshot in Chromium and Firefox still lists all 3 tabs on / by name, "
                      "with one selected tab in Chromium and Firefox.", cause["consequence"])

    def test_ticket_naming_another_element_type_is_not_matched(self):
        rows = [check("4.1.2", "control-name-role-state", "/about", b,
                      {"element": "tag-filter", "label": "", "form": True, "snapshot": "- combobox:"}) for b in ("chromium", "firefox")]
        tickets = [jira("MWS-519", ["4.1.2"], ["/about"], "[Restaurants] Filter dropdown has no label"),
                   jira("MWS-520", ["2.4.7", "4.1.2"], ["/about"], "[Restaurants] Filter buttons have no focus indicator or selected state")]
        tickets[0]["component"], tickets[1]["component"] = "Restaurant type filter", "Restaurant filter buttons"
        frog, pages = self.frog()
        report = assess.reduce(frog, pages, rows, jira_findings.convert(tickets), {})
        cause = next(c for c in report["root_causes"] if c["rule"] == "control-name-role-state")
        self.assertEqual(cause["jira"], ["MWS-519"])
        self.assertEqual(report["validation"]["found"], 1)
        button = check("4.1.2", "tab-focus-preserves-context", "/about", "chromium",
                       {"expected": {"tag": "BUTTON", "text": ""}, "active": {"tag": "INPUT", "text": ""}})
        self.assertEqual(assess.cause_types({"title": "unnamed button", "sample": button["evidence"]}), {"button", "textbox"})
        self.assertEqual(assess.cause_types({"title": "3 elements on front", "sample": button["evidence"]}), set())

    def test_ticket_naming_the_same_element_type_matches_a_local_cause(self):
        rows = [check("2.4.7", "focus-pixel-difference", "/about", "chromium", {"tag": "BUTTON", "text": "Any Terminal"}),
                *[check("2.4.7", "focus-pixel-difference", p, "chromium", {"tag": "BUTTON", "text": ""}, template=t)
                  for p, t in (("/", "front"), ("/about", "page"), ("/news/a", "article"))]]
        ticket = jira("MWS-520", ["2.4.7", "4.1.2"], ["/about"], "[Restaurants] Filter buttons have no focus indicator or selected state")
        ticket["component"] = "Restaurant filter buttons"
        frog, pages = self.frog()
        causes = {c["title"]: c for c in assess.reduce(frog, pages, rows, jira_findings.convert([ticket]), {})["root_causes"]}
        self.assertEqual(causes["button 'Any Terminal'"]["jira"], ["MWS-520"])
        # A control seen across most templates is not identified with one page's named component.
        self.assertEqual(causes["unnamed button"]["jira"], [])
        # Found only under the criterion the matched evidence supports.
        per = assess.reduce(frog, pages, rows, jira_findings.convert([ticket]), {})["validation"]["per_criterion"]
        self.assertEqual((per["2.4.7"]["found"], per["2.4.7"]["missed"]), (1, 0))
        self.assertEqual((per["4.1.2"]["found"], per["4.1.2"]["missed"]), (0, 1))

    def test_pass_lead_counts_pages_states_and_templates(self):
        rows = [check("2.4.3", "tab-stop-order", p, "chromium", {}, result="pass", template=t, state=st)
                for p, t, st in (("/", "front", None), ("/about", "page", None), ("/about", "page", "menu open"))]
        rows.append(check("2.4.3", "tab-stop-order", "/news/a", "chromium", {}, result="inconclusive", template="article"))
        frog, pages = self.frog()
        row = {r["id"]: r for r in assess.reduce(frog, pages, rows, [], {})["criteria"]}["2.4.3"]
        self.assertIn("Browser checks passed at least once on 3 of the 4 sampled pages and states (2 templates)", row["evidence"])

    def test_clean_token_counts_combinations_where_every_reading_passed(self):
        rows = [check("2.1.2", "tab-traversal-exit", p, b, {}, result=r)
                for p, b, r in (("/", "chromium", "pass"), ("/", "firefox", "inconclusive"),
                                ("/a", "chromium", "pass"), ("/a", "firefox", "pass"))]
        self.assertEqual(assess.run_counts("{{clean:tab-traversal-exit}} of {{combos:tab-traversal-exit}}", rows, []), "1 of 2")
        self.assertEqual(assess.token_problems("{{clean:tab-traversal-exit}}"), [])
        self.assertEqual(assess.token_problems("{{clean:tab-traversal-exit:pass}}"), ["{{clean:tab-traversal-exit:pass}}"])

    def test_contrast_title_names_the_cropped_texts_and_the_colours(self):
        doc = {"groups": [{"criterion": "1.4.3", "kind": "text", "selector": "a.nav-link", "foreground": [250, 250, 250],
                           "background": [101, 118, 139], "samples": [
                               {"page": "/b", "browser": "chromium", "text": "Zeta", "ratio": 4.45, "threshold": 4.5, "result": "fail",
                                "background": [101, 118, 139], "crops": ["z.png", "z-bg.png"]},
                               {"page": "/b", "browser": "chromium", "text": "Alpha", "ratio": 4.46, "threshold": 4.5, "result": "fail",
                                "crops": ["a.png", "a-bg.png"]},
                               {"page": "/a", "browser": "chromium", "text": "About", "ratio": 4.47, "threshold": 4.5, "result": "fail",
                                "crops": ["c.png", "c-bg.png"]}]}]}
        g = issues.group_contrast(doc)[0]
        self.assertEqual(g["texts"][:2], ["Zeta", "Alpha"])
        self.assertEqual(g["crops"], ["z.png", "z-bg.png", "a.png", "a-bg.png"])
        frog, pages = self.frog()
        cause = next(c for c in assess.reduce(frog, pages, [], [], {}, contrast=doc)["root_causes"] if c["source"] == "contrast")
        self.assertTrue(cause["title"].startswith("'Zeta', 'Alpha'"))
        self.assertIn("lowest 4.45:1 against 4.5:1, #FAFAFA text on #65768B", cause["consequence"])

    def test_notes_carried_classifications_worksheet_and_jira_column_render(self):
        frog, pages = self.frog([T.violation("label", "/about")])
        f = jira_findings.convert([jira("MWS-1", ["1.3.1", "4.1.2"], ["/about"], "Field has no label", ["label"])])
        precision = [{"id": "x", "verdict": "true_positive", "classified_by": "model", "source": "axe", "carried_from": "1748"},
                     {"id": "y", "verdict": "true_positive", "classified_by": "model", "source": "axe"}]
        report = assess.reduce(frog, pages, [], f, {}, precision=precision)
        cid = next(c["id"] for c in report["root_causes"] if c["rule"] == "label")
        report = assess.reduce(frog, pages, [], f, {"notes": [{"id": cid, "note": "The field has no label element", "reviewer": "Pat"}]},
                               precision=precision)
        page = self.page(report)
        self.assertIn("Cause: The field has no label element.", page)
        self.assertIn("Noted by Pat", page)
        self.assertIn("1 of the 2 classifications carry over unchanged from run 1748.", page)
        self.assertIn('<a href="expert-guide.html">expert-guide.html</a>', page)
        self.assertIn(">Known Jira issues<", page)
        self.assertIn("An issue counts as found under a criterion only when the evidence that matched it supports that criterion", page)
        self.assertNotIn("Found column sums to", page)


if __name__ == "__main__":
    unittest.main()


class WidgetExposure(unittest.TestCase):
    def rows(self, browser, items):
        return [{"check": "control-name-role-state", "page": "/", "browser": browser,
                 "evidence": json.dumps({"snapshot": f'- tab "{n}"' + (" [selected]" if sel else "")})}
                for n, sel in items]

    def test_separate_reads_never_claim_simultaneous_selection(self):
        rows = (self.rows("chromium", [("A", True), ("B", True)])
                + self.rows("firefox", [("A", True), ("B", False)]))
        text = assess.widget_exposure({"pages": ["/"]}, rows)
        self.assertIn("one selected tab in Firefox", text)
        self.assertNotIn("several", text)
        self.assertNotIn("one selected tab in Chromium", text)
        self.assertIn("Playwright's ARIA snapshot", text)


if __name__ == "__main__":
    unittest.main()


class RunState(JudgeFixture):
    def test_rerender_with_only_run_reproduces_what_apply_wrote(self):
        self.apply_good()
        applied = (self.run_dir / "report.json").read_text()
        self.assertEqual(self.report()["criteria"][[r["id"] for r in self.report()["criteria"]].index("2.4.2")]["status"],
                         "proposed")
        assess.main(["--run", str(self.run_dir)])
        self.assertEqual((self.run_dir / "report.json").read_text(), applied)

    def test_the_flags_alone_drop_the_proposals_and_run_keeps_them(self):
        self.apply_good()
        def status():
            return {r["id"]: r["status"] for r in self.report()["criteria"]}["2.4.2"]
        assess.main(json.loads((self.run_dir / "assess-args.json").read_text()))
        self.assertEqual(status(), "needs_manual_check")
        assess.main(["--run", str(self.run_dir)])
        self.assertEqual(status(), "proposed")
        assess.main(["--run", str(self.run_dir), "--proposals", str(self.run_dir / "none.json")])
        self.assertEqual(status(), "needs_manual_check")

    def test_run_date_is_the_runs_own_and_flags_override(self):
        self.apply_good()
        self.assertEqual(self.report()["run_date"], "2026-12-04")
        assess.main(["--run", str(self.run_dir)])
        self.assertEqual(self.report()["run_date"], "2026-12-04")
        doc = {"frog": str(Path(T.TMP.name)), "pages": "../pages.json", "checks": "checks", "site": "demo",
               "baseline": "", "meta": None, "run_date": "2025-01-02", "pdf": False,
               "findings": None, "manual": None, "crawl_list": None}
        (self.run_dir / "assess-args.json").unlink()
        (self.run_dir / "run.json").write_text(json.dumps(doc))
        assess.main(["--run", str(self.run_dir)])
        self.assertEqual(self.report()["run_date"], "2025-01-02")
        assess.main(["--run", str(self.run_dir), "--run-date", "2026-01-01"])
        self.assertEqual(self.report()["run_date"], "2026-01-01")

    def test_a_copy_of_a_run_renders_from_itself(self):
        self.apply_good()
        before = (self.run_dir / "report.json").read_text()
        copy = Path(T.TMP.name) / "copy"
        shutil.copytree(self.run_dir, copy)
        (copy / "report.json").unlink()
        assess.main(["--run", str(copy)])
        self.assertEqual((self.run_dir / "report.json").read_text(), before)
        again = json.loads((copy / "report.json").read_text())
        original = json.loads(before)
        self.assertEqual([(r["id"], r["status"]) for r in again["criteria"]],
                         [(r["id"], r["status"]) for r in original["criteria"]])
        self.assertEqual([c["id"] for c in again["root_causes"]], [c["id"] for c in original["root_causes"]])

    def test_run_needs_a_recorded_run(self):
        empty = Path(T.TMP.name) / "empty"
        empty.mkdir()
        with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
            assess.main(["--run", str(empty)])


class Manifest(T.Base):
    def test_manifest_pins_the_tool_dependencies_and_inputs(self):
        crawl_list = Path(T.TMP.name) / "crawl-list.txt"
        crawl_list.write_text("https://demo.ddev.site/\n")
        data = {"violations": [{"help_url": "https://dequeuniversity.com/rules/axe/4.10/label?application=SF"}],
                "incomplete": []}
        m = run_assessment.manifest({"sf_version": "25.1", "ddev_project": "demo", "commit": "abc1234"},
                                    {"playwright": "1.65.1", "browsers": {"chromium": "159.0"}}, data, crawl_list)
        self.assertEqual({k: m[k] for k in ("screaming_frog", "axe_rules", "playwright", "browsers", "ddev_project",
                                            "site_commit")},
                         {"screaming_frog": "25.1", "axe_rules": "4.10", "playwright": "1.65.1",
                          "browsers": {"chromium": "159.0"}, "ddev_project": "demo", "site_commit": "abc1234"})
        self.assertEqual(m["config_sha256"], hashlib.sha256(run_assessment.CONFIG.read_bytes()).hexdigest())
        self.assertEqual(m["crawl_list_sha256"], hashlib.sha256(crawl_list.read_bytes()).hexdigest())
        self.assertIn("tool_commit", m)
        none = run_assessment.manifest({}, {}, {"violations": [], "incomplete": []}, None)
        self.assertIsNone(none["axe_rules"])
        self.assertIsNone(none["crawl_list_sha256"])

    def test_run_json_paths_inside_the_run_are_relative(self):
        out = Path(T.TMP.name).resolve() / "run"
        self.assertEqual(run_assessment.inside(out / "frog" / "2026", out), "frog/2026")
        self.assertEqual(run_assessment.inside("/elsewhere/manual.json", out), str(Path("/elsewhere/manual.json").resolve()))


class Timing(T.Base):
    def test_stages_accumulate_and_land_in_run_meta(self):
        out = Path(T.TMP.name)
        (out / "run-meta.json").write_text(json.dumps({"commit": "abc"}))
        timing = {}
        with run_assessment.timed(timing, "crawl"):
            pass
        with run_assessment.timed(timing, "crawl"):
            pass
        timing.update(checks=12.5, pdf=1.5)
        with self.assertRaises(ValueError), run_assessment.timed(timing, "reduce"):
            raise ValueError("a failed stage still records its time")
        run_assessment.record_timing(out, timing)
        meta = json.loads((out / "run-meta.json").read_text())
        self.assertEqual(meta["commit"], "abc")
        self.assertEqual(set(meta["timing"]), {"crawl", "checks", "pdf", "reduce", "total"})
        self.assertAlmostEqual(meta["timing"]["total"], 14.0, delta=0.5)


class Usage(JudgeFixture):
    def method(self):
        return (self.run_dir / "report.html").read_text()

    def test_shape_is_validated(self):
        self.assertEqual(assess.valid_usage(GOOD_USAGE), [])
        for bad in ({**GOOD_USAGE, "model": ""}, {**GOOD_USAGE, "input_tokens": "9"}, {**GOOD_USAGE, "output_tokens": True},
                    {**GOOD_USAGE, "wall_seconds": -1}, {k: v for k, v in GOOD_USAGE.items() if k != "effort"}, []):
            self.assertTrue(assess.valid_usage(bad), bad)

    def test_report_states_the_judgment_cost_or_that_it_is_not_recorded(self):
        self.apply_good(usage=True)
        self.assertIn("Judgment: claude-opus-5-5 (high), 150,500 tokens, 12.6 minutes.", self.method())
        self.assertEqual(self.report()["judgment_usage"], GOOD_USAGE)
        (self.run_dir / "judgment" / "usage.json").unlink()
        assess.main(["--run", str(self.run_dir)])
        self.assertIn("Judgment: not recorded.", self.method())
        self.assertIsNone(self.report()["judgment_usage"])

    def test_apply_warns_when_usage_is_missing_and_rejects_a_bad_shape(self):
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            self.apply_good(usage=False)
        self.assertIn("usage.json is missing", err.getvalue())
        self.assertIn("Judgment: not recorded.", self.method())
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            self.apply_good(usage=True)
        self.assertNotIn("usage.json", err.getvalue())
        (self.run_dir / "judgment" / "usage.json").write_text(json.dumps({**GOOD_USAGE, "output_tokens": "many"}))
        with self.assertRaisesRegex(SystemExit, "usage.json rejected"):
            judge.apply(self.run_dir)

    def test_prepare_readme_asks_for_usage(self):
        judge.prepare(self.run_dir)
        readme = (self.run_dir / "judgment" / "README.md").read_text()
        for part in ("judgment/usage.json", '"input_tokens"', '"wall_seconds"', '"classified_by"'):
            self.assertIn(part, readme)


class BareNumbers(T.Base):
    def proposal(self, text):
        return [{"criterion": "1.3.4", "proposed": "pass", "confidence": "high", "rationale": text,
                 "confirm_steps": ["x"]}]

    def test_a_count_typed_into_prose_is_rejected(self):
        self.assertEqual(judge.bare_numbers("Found on 12 pages and 3 templates, 1,204 rows; 1 page."), ["12", "3", "1,204"])
        problems = judge.check_proposals(self.proposal("The check passed on 12 pages."), Path(T.TMP.name), None)
        self.assertEqual(len(problems), 1)
        self.assertIn("bare number 12", problems[0])

    def test_tokens_criteria_ratios_sizes_dates_keys_and_quotes_are_not_counts(self):
        text = ("{{rows:phone-orientation:pass}} passes on {{pages:phone-orientation}} pages under 1.4.3 and 2.4.11; "
                "contrast is 4.5:1 and 3:1; at 320px, a 320-pixel or 320 CSS pixels viewport (390×844) and 200% zoom; "
                "reviewed 2026-12-04 in 2026; ticket MWS-502; the tag \"24-Hour\" and \u201c12 stops\u201d; "
                "one page, 0 errors, 1 trap.")
        self.assertEqual(judge.bare_numbers(text), [])
        self.assertEqual(judge.check_proposals(self.proposal(text), Path(T.TMP.name), None), [])

    def test_a_label_joined_to_a_capital_is_not_a_count_but_a_counted_noun_is(self):
        self.assertEqual(judge.bare_numbers("The 24-Hour filter and the \"24 hour\" tag"), [])
        self.assertEqual(judge.bare_numbers("A 48-page report with 24-Hour parking"), ["48"])
