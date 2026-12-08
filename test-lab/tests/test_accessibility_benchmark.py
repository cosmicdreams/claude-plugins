"""Tests for test-lab:assess-accessibility's benchmark scorer, on synthetic checks.json rows."""
import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

SKILL = Path(__file__).resolve().parents[1] / "skills" / "assess-accessibility"
sys.path.insert(0, str(SKILL / "scripts"))

import benchmark  # noqa: E402

ANSWERS = {"pages": [
    {"path": "/trap.html", "file": "pages/trap.html", "template": "trap",
     "failing": [{"check": "tab-traversal-exit", "criterion": "2.1.2", "element": "Trap", "match": "Traps Tab"}],
     "clean": [{"element": "Holds once", "match": "Holds focus once"}]},
    {"path": "/focus.html", "file": "pages/focus.html", "template": "focus",
     "failing": [{"check": "focus-pixel-difference", "criterion": "2.4.7", "element": "No ring", "match": "No ring"},
                 {"check": "contrast-focus-outline", "criterion": "1.4.11", "element": "Pale", "match": "Pale outline"}],
     "clean": [{"element": "Animated card", "check": "focus-pixel-difference", "match": "Learn more"}]},
]}


def row(browser, page, check, criterion, result, **evidence):
    return {"browser": browser, "page": page, "check": check, "criterion": criterion, "state": None,
            "result": result, "evidence": json.dumps(evidence)}


class Score(unittest.TestCase):
    def test_true_false_positives_and_misses_per_browser(self):
        checks = [
            row("chromium", "/trap.html", "tab-traversal-exit", "2.1.2", "fail", trap={"text": "Traps Tab"}),
            # The backward traversal finds the same trap: still one true positive.
            row("chromium", "/trap.html", "tab-traversal-exit", "2.1.2", "fail", trap={"text": "Traps Tab"}),
            row("chromium", "/focus.html", "focus-pixel-difference", "2.4.7", "fail", text="No ring"),
            row("chromium", "/focus.html", "focus-pixel-difference", "2.4.7", "fail", text="Learn more"),
            row("firefox", "/trap.html", "tab-traversal-exit", "2.1.2", "inconclusive", trap={"text": "Traps Tab"}),
            row("firefox", "/focus.html", "focus-pixel-difference", "2.4.7", "pass", text="Learn more"),
            row("firefox", "/other.html", "focus-pixel-difference", "2.4.7", "fail", text="Not in the key"),
        ]
        contrast = {"groups": [{"criterion": "1.4.11", "kind": "focus-outline", "selector": "button", "samples": [
            {"browser": "chromium", "page": "/focus.html", "state": None, "criterion": "1.4.11", "kind": "focus-outline",
             "text": "Pale outline", "result": "fail", "crops": ["a.png"]},
            {"browser": "firefox", "page": "/trap.html", "state": None, "criterion": "1.4.11", "kind": "focus-outline",
             "text": "Holds focus once", "result": "fail"}]}]}
        result = benchmark.score(ANSWERS, checks, contrast)

        self.assertEqual(result["browsers"], ["chromium", "firefox"])
        self.assertEqual(result["by_browser"]["chromium"], {"tp": 3, "fp": 1, "fn": 0, "leads": 0,
                                                            "precision": 0.75, "recall": 1.0})
        self.assertEqual(result["by_browser"]["firefox"], {"tp": 0, "fp": 1, "fn": 3, "leads": 1,
                                                           "precision": 0.0, "recall": 0.0})
        self.assertEqual(result["by_check"]["tab-traversal-exit"], {"tp": 1, "fp": 0, "fn": 1, "leads": 1,
                                                                   "precision": 1.0, "recall": 0.5})
        self.assertEqual(result["by_criterion"]["2.4.7"]["fp"], 1)
        self.assertEqual(result["totals"], {"tp": 3, "fp": 2, "fn": 3, "leads": 1, "precision": 0.6, "recall": 0.5})
        traps = {(u["browser"], u["check"], u["element"]) for u in result["false_positives"] if u["clean_trap"]}
        self.assertEqual(traps, {("chromium", "focus-pixel-difference", "Animated card"),
                                 ("firefox", "contrast-focus-outline", "Holds once")})

    def test_a_clean_item_scoped_to_one_check_does_not_name_others(self):
        checks = [row("chromium", "/focus.html", "control-name-role-state", "4.1.2", "fail", element="Learn more")]
        [unit] = benchmark.score(ANSWERS, checks, {})["false_positives"]
        self.assertFalse(unit["clean_trap"])
        self.assertEqual(unit["element"], "Learn more")

    def test_a_row_must_match_check_criterion_and_evidence(self):
        checks = [row("webkit", "/trap.html", "tab-traversal-exit", "2.4.3", "fail", trap={"text": "Traps Tab"}),
                  row("webkit", "/trap.html", "tab-stop-order", "2.1.2", "fail", text="Traps Tab"),
                  row("webkit", "/trap.html", "tab-traversal-exit", "2.1.2", "fail", trap={"text": "Another"})]
        result = benchmark.score(ANSWERS, checks, {})
        self.assertEqual(result["by_check"]["tab-traversal-exit"]["tp"], 0)
        self.assertEqual(result["totals"]["fp"], 3)

    def test_states_of_one_false_positive_are_listed_once(self):
        checks = [dict(row("chromium", "/focus.html", "focus-pixel-difference", "2.4.7", "fail", text="Learn more"), state=s)
                  for s in (None, "After a click", "After a click")]
        [unit] = benchmark.score(ANSWERS, checks, {})["false_positives"]
        self.assertEqual(unit["states"], ["baseline", "After a click"])

    def test_cli_prints_tables_and_writes_benchmark_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            run = Path(tmp)
            (run / "answers.json").write_text(json.dumps(ANSWERS))
            (run / "checks.json").write_text(json.dumps([
                row("chromium", "/focus.html", "focus-pixel-difference", "2.4.7", "fail", text="Learn more")]))
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                benchmark.main(["--answers", str(run / "answers.json"), "--run", str(run)])
            text = out.getvalue()
            self.assertIn("total: TP 0  FP 1  FN 3", text)
            self.assertIn("chromium /focus.html focus-pixel-difference (baseline): Animated card", text)
            self.assertEqual(json.loads((run / "benchmark.json").read_text())["totals"]["fp"], 1)

    def test_shipped_answer_key_is_consistent(self):
        key = json.loads((SKILL / "benchmark" / "answers.json").read_text())
        paths = [p["path"] for p in key["pages"]]
        self.assertEqual(len(paths), len(set(paths)))
        for page in key["pages"]:
            html = (SKILL / "benchmark" / page["file"]).read_text()
            leads = page.get("leads", [])
            self.assertTrue(page["failing"] or page["clean"] or leads, page["path"])
            for item in page["failing"] + leads:
                self.assertTrue({"check", "criterion", "element", "match"} <= set(item), item)
            for item in page["failing"] + page["clean"] + leads:
                # A match on visible text or an id must name something on the page.
                needle = item["match"].split('"')[-2] if item["match"].startswith('"') else item["match"]
                self.assertIn(needle, html, (page["path"], item["match"]))


if __name__ == "__main__":
    unittest.main()
