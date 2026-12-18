"""Tests for test-lab:assess-accessibility's reproduction step (repro.py) and confidence model."""
import json
import sys
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1] / "skills" / "assess-accessibility" / "scripts"
sys.path.insert(0, str(SCRIPTS))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import assess  # noqa: E402
import confidence  # noqa: E402
import repro  # noqa: E402
import test_assess_accessibility as T  # noqa: E402


def row(check, result, page="/", browser="chromium", state=None, template="front", criterion="3.2.1", **evidence):
    return {"criterion": criterion, "check": check, "page": page, "browser": browser, "state": state,
            "template": template, "viewport": "1280x800", "result": result, "evidence": json.dumps(evidence)}


LINK = {"tag": "A", "text": "Departures"}
SEARCH = {"tag": "INPUT", "text": ""}


class Confidence(unittest.TestCase):
    def cause(self, source="browser", **kw):
        return {"source": source, "rule": "focus-pixel-difference", **kw}

    def test_source_sets_the_starting_level(self):
        self.assertEqual(confidence.score(self.cause("axe"))[0], "high")
        self.assertEqual(confidence.score(self.cause("contrast"))[0], "high")
        self.assertEqual(confidence.score(self.cause("browser"))[0], "medium")
        self.assertEqual(confidence.score(self.cause("review"))[0], "medium")

    def test_reproduction_raises_and_an_inconclusive_one_lowers(self):
        self.assertEqual(confidence.score(self.cause(repro={"reproduced": True}))[0], "high")
        level, reason, factors = confidence.score(self.cause("review", repro={"reproduced": "inconclusive"}))
        self.assertEqual((level, factors["score"]), ("low", 1))
        self.assertIn("reproduction inconclusive", reason)

    def test_agreement_counts_only_browsers_where_every_reading_failed(self):
        mixed = confidence.agreement([("chromium", "fail"), ("chromium", "pass"), ("firefox", "fail"),
                                      ("firefox", "pass"), ("webkit", "fail"), ("webkit", "inconclusive")])
        self.assertEqual(mixed, {"read": ["chromium", "firefox", "webkit"], "agree": ["webkit"],
                                 "mixed": ["chromium", "firefox"]})
        level, reason, _ = confidence.score(self.cause(agreement=mixed))
        self.assertEqual(level, "medium")
        self.assertIn("also passed elsewhere", reason)
        every = confidence.agreement([(b, "fail") for b in ("chromium", "firefox", "webkit")])
        self.assertEqual(confidence.score(self.cause(agreement=every))[0], "high")
        # One browser alone neither raises nor lowers.
        one = confidence.agreement([("firefox", "fail")])
        self.assertEqual(confidence.score(self.cause(agreement=one))[2]["score"], 3)

    def test_benchmark_precision_moves_a_check_and_absent_checks_get_nothing(self):
        precise = {"checks": {"focus-pixel-difference": {"precision": 1.0, "tp": 9, "fp": 0},
                              "contrast-text": {"precision": 0.7, "tp": 7, "fp": 3}}}
        self.assertEqual(confidence.score(self.cause(), precise)[2]["score"], 4)
        self.assertEqual(confidence.score(self.cause("contrast"), precise)[2]["score"], 3)
        self.assertEqual(confidence.score(self.cause(rule="tab-stop-order"), precise)[2]["score"], 3)
        few = {"checks": {"focus-pixel-difference": {"precision": 1.0, "tp": 2, "fp": 0}}}
        self.assertEqual(confidence.score(self.cause(), few)[2]["score"], 3)

    def test_mixed_readings_and_inconclusive_reproduction_land_low(self):
        mixed = confidence.agreement([("chromium", "fail"), ("chromium", "pass"), ("webkit", "fail"), ("webkit", "pass")])
        self.assertEqual(confidence.score(self.cause(agreement=mixed, repro={"reproduced": "inconclusive"}))[0], "low")


class Reproduce(unittest.TestCase):
    def test_element_key_is_the_element_checked_not_where_focus_went(self):
        moved = row("tab-focus-preserves-context", "fail", direction="forward", expected=LINK, active=SEARCH)
        held = row("tab-focus-preserves-context", "pass", direction="forward", expected=LINK, active=LINK)
        self.assertEqual(repro.element_key(moved), repro.element_key(held))
        direct = row("direct-focus-preserves-context", "fail", element=LINK, after=SEARCH)
        self.assertEqual(repro.element_key(direct), (None, "a 'departures'"))

    def target(self, check="tab-focus-preserves-context", keys=(("forward", "a 'departures'"),)):
        return {"check": check, "keys": [list(k) for k in keys]}

    def test_outcome_reads_fail_pass_and_nothing(self):
        t = self.target()
        fail = row("tab-focus-preserves-context", "fail", direction="forward", expected=LINK, active=SEARCH)
        ok = row("tab-focus-preserves-context", "pass", direction="forward", expected=LINK, active=LINK)
        other = row("tab-focus-preserves-context", "fail", direction="forward", expected={"tag": "A", "text": "Parking"},
                    active=SEARCH)
        self.assertEqual(repro.outcome(t, {"rows": [ok, fail]})[0], "reproduced")
        verdict, seen = repro.outcome(t, {"rows": [ok, other]})
        self.assertEqual(verdict, "not_reproduced")
        self.assertEqual(len(seen), 1)
        self.assertEqual(repro.outcome(t, {"rows": [other]})[0], "inconclusive")
        self.assertEqual(repro.outcome(t, {"rows": [], "error": "timeout"})[0], "inconclusive")
        self.assertEqual(repro.outcome(t, None)[0], "inconclusive")

    def test_a_page_level_pass_answers_a_trap_in_the_same_direction(self):
        t = self.target("tab-traversal-exit", (("forward", "button 'trap'"),))
        passed = row("tab-traversal-exit", "pass", criterion="2.1.2", direction="forward", stops=9)
        backward = row("tab-traversal-exit", "pass", criterion="2.1.2", direction="backward", stops=9)
        self.assertEqual(repro.outcome(t, {"rows": [passed]})[0], "not_reproduced")
        self.assertEqual(repro.outcome(t, {"rows": [backward]})[0], "inconclusive")

    def test_contrast_matches_selector_without_ids_and_colour(self):
        t = {"check": "pixel-contrast", "keys": [["span.badge", [250, 250, 250]]]}
        sample = {"selector": "span.badge#x1", "foreground": [250, 250, 250], "result": "pass"}
        self.assertEqual(repro.outcome(t, {"contrast": [sample]})[0], "not_reproduced")
        self.assertEqual(repro.outcome(t, {"contrast": [{**sample, "result": "fail"}]})[0], "reproduced")

    def test_plan_targets_each_failing_browser_on_the_most_shared_page_state(self):
        rows = [row("tab-focus-preserves-context", "fail", page=p, browser=b, direction="forward", expected=LINK,
                    active=SEARCH, template=t) for p, t in (("/a", "x"), ("/", "front")) for b in ("chromium", "webkit")]
        rows.append(row("focus-pixel-difference", "fail", page="/", template="front", criterion="2.4.7", **LINK))
        causes = repro.causes(rows, {})
        targets = repro.plan(causes, {})
        self.assertEqual(sorted((t["check"], t["browser"], t["page"]) for t in targets), [
            ("focus-pixel-difference", "chromium", "/"), ("tab-focus-preserves-context", "chromium", "/"),
            ("tab-focus-preserves-context", "webkit", "/")])
        items = repro._items(targets)
        self.assertEqual(sorted(i["checks"] for i in items.values()),
                         [["tab-focus-preserves-context"], ["tab-focus-preserves-context", "focus-pixel-difference"]])

    def test_search_pages_and_states_are_never_targets(self):
        for page in ("/search", "/logan-airport/search", "/news?keyword=x", "/?search_api_fulltext=y"):
            self.assertTrue(repro.is_search(page), page)
        self.assertTrue(repro.is_search("/", {"name": "Type", "steps": [{"fill": {"selector": "#edit-keyword", "value": "a"}}]}))
        self.assertFalse(repro.is_search("/flights?tag=24-Hour"))
        rows = [row("tab-focus-preserves-context", "fail", page="/search", direction="forward", expected=LINK, active=SEARCH)]
        self.assertEqual(repro.plan(repro.causes(rows, {}), {}), [])

    def test_only_high_contrast_is_reproduced(self):
        groups = {"groups": [{"criterion": "1.4.3", "kind": "text", "selector": sel, "foreground": [9, 9, 9],
                              "samples": [{"page": "/", "browser": "chromium", "result": "fail", "ratio": ratio,
                                           "threshold": 4.5, "text": sel}]}
                             for sel, ratio in (("span.low", 2.1), ("span.medium", 3.9))]}
        self.assertEqual([c["selector"] for c in repro.causes([], groups)], ["span.low"])

    def test_demote_makes_failures_of_unreproduced_causes_inconclusive(self):
        rows = [row("tab-focus-preserves-context", "fail", direction="forward", expected=LINK, active=SEARCH, browser=b)
                for b in ("chromium", "firefox")]
        cause = repro.causes(rows, {})[0]
        doc = {"causes": [{**{k: cause[k] for k in ("id", "source", "check", "title", "criteria", "pages", "browsers",
                                                   "members", "templates", "merged")}, "reproduced": False}]}
        demoted, _, gone = repro.demote(rows, {}, doc)
        self.assertEqual({r["result"] for r in demoted}, {"inconclusive"})
        self.assertEqual({r["result"] for r in rows}, {"fail"})
        self.assertEqual([g["id"] for g in gone], [cause["id"]])
        doc["causes"][0]["reproduced"] = "inconclusive"
        self.assertEqual(repro.demote(rows, {}, doc)[0], rows)


class Report(T.Base):
    def test_a_cause_that_did_not_reproduce_is_a_lead_not_a_root_cause(self):
        rows = [row("tab-focus-preserves-context", "fail", page="/about", template="about", direction="forward",
                    expected=LINK, active=SEARCH, browser=b) for b in ("chromium", "firefox", "webkit")]
        cause = repro.causes(rows, {})[0]
        entry = {**{k: cause[k] for k in ("id", "source", "check", "title", "criteria", "pages", "browsers", "members",
                                          "templates", "merged")}, "reproduced": False, "path": f"repro/{cause['id']}/repro.json",
                 "by_browser": {"chromium": {"page": "/about", "state": None, "attempts": [
                     {"attempt": 1, "outcome": "not_reproduced", "observations": [], "before": "b.png", "after": "a.png"}]}}}
        demoted, contrast, gone = repro.demote(rows, {}, {"causes": [entry]})
        T.make_export(T.TMP.name, [], [])
        report = assess.reduce(T.frog_inputs.load(T.TMP.name), T.pages_doc(), demoted, [], {}, contrast=contrast,
                               not_reproduced=gone)
        self.assertFalse([c for c in report["root_causes"] if c["source"] == "browser"])
        self.assertEqual([x["id"] for x in report["not_reproduced"]], [cause["id"]])
        crit = {r["id"]: r for r in report["criteria"]}["3.2.1"]
        self.assertNotEqual(crit["status"], "proposed")
        self.assertTrue(any("did not reproduce" in lead for lead in crit["leads"]))

    def test_confidence_orders_causes_within_a_severity(self):
        rows = [row("focus-pixel-difference", "fail", page="/about", template="about", criterion="2.4.7", browser=b,
                    tag="A", text="Always") for b in ("chromium", "firefox", "webkit")]
        # Fails on the page and passes on the same page in a scripted state, in each browser: mixed.
        rows += [row("focus-pixel-difference", r, page=p, template=t, state=st, criterion="2.4.7", browser=b, tag="A",
                     text="Sometimes")
                 for p, t, st, r in (("/", "front", None, "fail"), ("/news/a", "news", None, "fail"),
                                     ("/", "front", "Filtered", "pass")) for b in ("chromium", "firefox")]
        T.make_export(T.TMP.name, [], [])
        report = assess.reduce(T.frog_inputs.load(T.TMP.name), T.pages_doc(), rows, [], {})
        causes = [(c["title"], c["confidence"]) for c in report["root_causes"] if c["source"] == "browser"]
        self.assertEqual(causes, [("a 'Always'", "high"), ("a 'Sometimes'", "medium")])


if __name__ == "__main__":
    unittest.main()
