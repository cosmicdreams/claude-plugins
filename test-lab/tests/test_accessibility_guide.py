"""Tests for test-lab:assess-accessibility's expert guide (expert-guide.html) and the converter
that turns its downloaded answers into manual.json and judgment/precision.json."""
import contextlib
import io
import json
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_assess_accessibility as T  # noqa: E402
from test_accessibility_judgment import GOOD_USAGE, JudgeFixture  # noqa: E402

import assess  # noqa: E402
import guide  # noqa: E402
import guide_answers  # noqa: E402
import judge  # noqa: E402


class GuideFixture(JudgeFixture):
    def setUp(self):
        super().setUp()
        # Two axe causes, so the precision section has something to classify.
        T.make_export(Path(T.TMP.name), [T.violation("image-alt", "/"), T.violation("link-name", "/about")])
        self.args = json.loads((self.run_dir / "assess-args.json").read_text())
        assess.main(self.args)
        self.apply_good()

    def answers(self, **over):
        doc = {"format": guide.FORMAT, "site": "demo", "run_date": "2026-12-04", "reviewer": "Pat Expert",
               "date": "2026-12-08",
               "criteria": {"2.4.2": {"verdict": "pass", "proposed": "pass", "note": "titles name pages"},
                            "2.4.3": {"verdict": "fail", "severity": "High", "note": "focus enters a closed menu"},
                            "1.2.1": {"verdict": "not_applicable", "note": "no media"},
                            "2.2.1": {"verdict": "cant_tell"}},
               "precision": {self.cause_ids()[0]: {"verdict": "true_positive", "note": "reproduced"}}}
        doc.update(over)
        path = Path(T.TMP.name) / "answers.json"
        path.write_text(json.dumps(doc))
        return path

    def cause_ids(self):
        return [c["id"] for c in guide.precision_items(self.report())]

    def convert(self, path, *extra):
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            guide_answers.main([str(path), str(self.run_dir), *extra])


class GuideGeneration(GuideFixture):
    def test_every_undecided_criterion_and_proposal_appears_exactly_once(self):
        report = self.report()
        html = (self.run_dir / guide.FILE).read_text()
        want = [r["id"] for r in report["criteria"] if r["status"] in ("proposed", "needs_manual_check")]
        self.assertIn("2.4.2", want)
        for cid in want:
            self.assertEqual(html.count(f'id="c-{cid}"'), 1, cid)
        shown = re.findall(r'<article class="item" id="c-([\d.]+)"', html)
        self.assertEqual(sorted(shown), sorted(want))
        for cid in (r["id"] for r in report["criteria"] if r["status"] in ("compliant", "not_compliant")):
            self.assertNotIn(f'id="c-{cid}"', html)

    def test_precision_items_are_a_stratified_subset_of_the_sample(self):
        report = self.report()
        sample = {c["id"] for c in judge.precision_sample(report)}
        picked = self.cause_ids()
        self.assertTrue(picked)
        self.assertLessEqual(len(picked), guide.PRECISION_ITEMS)
        self.assertLessEqual(set(picked), sample)
        html = (self.run_dir / guide.FILE).read_text()
        for cid in picked:
            self.assertEqual(html.count(f'id="p-{cid}"'), 1)

    def test_time_estimate_follows_the_item_count(self):
        report = self.report()
        work, sample = guide.items(report), guide.precision_items(report)
        minutes, kinds = guide.estimate(work, sample)
        self.assertEqual(kinds["confirm"], 1)
        self.assertEqual(minutes, 3 * kinds["confirm"] + 6 * kinds["decide"] + 2 * len(sample))
        self.assertIn(f"about {guide._hours(minutes)}", (self.run_dir / guide.FILE).read_text())

    def test_items_named_on_a_page_are_grouped_under_it_and_the_rest_across_the_sample(self):
        groups = guide.group_by_page(guide.items(self.report()))
        self.assertEqual(groups[0][0], "/")
        self.assertEqual([i["row"]["id"] for i in groups[0][1]], ["2.4.2"])
        self.assertIsNone(groups[-1][0])


class Converter(GuideFixture):
    def test_answers_become_manual_reviews_and_precision_rows_without_losing_entries(self):
        manual = self.run_dir / "inputs" / "manual.json"
        manual.parent.mkdir(exist_ok=True)
        earlier = {"reviews": [{"criterion": "3.1.2", "verdict": "pass", "reviewer": "Sam", "date": "2026-12-01"}],
                   "dismissals": [{"criterion": "2.4.7", "check": "c", "page": "/x", "reason": "iframe",
                                   "reviewer": "Sam", "date": "2026-12-01"}],
                   "suppress": [{"id": "axe-x", "reason": "static", "reviewer": "Sam", "date": "2026-12-01"}],
                   "notes": [{"id": "axe-y", "note": "why", "reviewer": "Sam", "date": "2026-12-01"}]}
        manual.write_text(json.dumps(earlier))
        model = [{"id": i, "source": "axe", "verdict": "true_positive", "note": "m", "evidence": [],
                  "classified_by": "model"} for i in self.cause_ids()]
        (self.run_dir / "judgment" / "precision.json").write_text(json.dumps(model))
        path = self.answers()
        self.convert(path)
        self.convert(path)  # twice: replaces its own entries, adds nothing
        got = json.loads(manual.read_text())
        self.assertEqual(got["suppress"], earlier["suppress"])
        self.assertEqual(got["notes"], earlier["notes"])
        self.assertEqual(got["dismissals"], earlier["dismissals"])
        self.assertEqual(got["reviews"][0], earlier["reviews"][0])
        new = {r.get("criterion") or r.get("confirms"): r for r in got["reviews"][1:]}
        self.assertEqual(len(got["reviews"]), 4)
        self.assertEqual(new["1.2.1"]["verdict"], "not_applicable")
        self.assertEqual((new["2.4.3"]["verdict"], new["2.4.3"]["severity"]), ("fail", "High"))
        self.assertEqual(new["2.4.2"]["confirms"], "2.4.2")
        self.assertNotIn("verdict", new["2.4.2"])
        rows = {r["id"]: r for r in self.report()["criteria"]}
        self.assertEqual(rows["2.4.2"]["status"], "compliant")
        self.assertEqual(rows["2.4.3"]["status"], "not_compliant")
        self.assertEqual(rows["2.4.3"]["severity"], "High")
        self.assertEqual(rows["1.2.1"]["status"], "not_applicable")
        self.assertEqual(rows["3.1.2"]["status"], "compliant")
        self.assertEqual(rows["2.2.1"]["status"], "needs_manual_check")
        prec = json.loads((self.run_dir / "judgment" / "precision.json").read_text())
        self.assertEqual(len(prec), len(model))
        self.assertEqual(sum(p["classified_by"] == "Pat Expert" for p in prec), 1)
        ps = self.report()["validation"]["precision_sample"]
        self.assertEqual(ps["by_classifier"], {"model": len(model) - 1, "person": 1})
        page = (self.run_dir / "report.html").read_text()
        self.assertIn(f"A person (1) and a model ({len(model) - 1}) classified", page)

    def test_invalid_answers_are_rejected_with_a_clear_message_and_nothing_written(self):
        manual = self.run_dir / "inputs" / "manual.json"
        cases = [({"format": "other"}, "not a guide answers file"),
                 ({"reviewer": " "}, "reviewer name is empty"),
                 ({"date": "8 Dec"}, "is not YYYY-MM-DD"),
                 ({"criteria": {"2.4.2": {"verdict": "maybe"}}}, "verdict 'maybe' is not one of"),
                 ({"criteria": {"9.9.9": {"verdict": "pass"}}}, "'9.9.9' is not a WCAG 2.1 A or AA criterion"),
                 ({"criteria": {"2.4.3": {"verdict": "fail", "severity": "Severe"}}}, "severity 'Severe'"),
                 ({"precision": {"axe-nope": {"verdict": "true_positive"}}}, "'axe-nope' is not a root cause"),
                 ({"site": "elsewhere.org"}, "answers are for elsewhere.org")]
        for over, message in cases:
            with self.subTest(message=message):
                err = io.StringIO()
                with self.assertRaises(SystemExit) as ctx, contextlib.redirect_stderr(err):
                    guide_answers.main([str(self.answers(**over)), str(self.run_dir), "--no-apply"])
                self.assertIn("answers rejected, nothing was written", str(ctx.exception))
                self.assertIn(message, str(ctx.exception))
                self.assertFalse(manual.exists())


class ApplyAfterReview(JudgeFixture):
    def test_apply_accepts_a_proposal_a_person_has_since_decided(self):
        self.apply_good()
        manual = Path(T.TMP.name) / "manual.json"
        manual.write_text(json.dumps({"reviews": [{"confirms": "2.4.2", "reviewer": "Pat", "date": "2026-12-08"}]}))
        args = json.loads((self.run_dir / "assess-args.json").read_text()) + ["--manual", str(manual)]
        (self.run_dir / "assess-args.json").write_text(json.dumps(args))
        (self.run_dir / "judgment" / "usage.json").write_text(json.dumps(GOOD_USAGE))
        with contextlib.redirect_stdout(io.StringIO()):
            assess.main(["--run", str(self.run_dir)])  # the review now decides 2.4.2
            judge.apply(self.run_dir)
        self.assertEqual({r["id"]: r for r in self.report()["criteria"]}["2.4.2"]["status"], "compliant")


if __name__ == "__main__":
    unittest.main()
