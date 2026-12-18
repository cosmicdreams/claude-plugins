"""Tests for test-lab:assess-accessibility's screen-reader-style transcript: built from a synthetic
ARIA snapshot and evidence.json, with skipped heading levels, empty and duplicate link names, form
controls and live-region events."""
import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_assess_accessibility as T  # noqa: E402,F401  (sets sys.path for the skill's scripts)

import assess  # noqa: E402
import benchmark  # noqa: E402
import criteria as C  # noqa: E402
import transcript  # noqa: E402

SNAPSHOT = """- banner:
  - 'link "Home: Massport"':
    - /url: /
  - navigation "Main":
    - list:
      - listitem:
        - link "Flights":
          - /url: /flights
      - listitem:
        - link "Learn more":
          - /url: /a
- main:
  - heading "Flight status" [level=1]
  - heading "Filters" [level=3]
  - heading "Results" [level=2]
  - paragraph: Some text.
  - form "Find a flight":
    - text: Airline
    - searchbox "Airline": Delta
    - checkbox "Nonstop" [checked]
    - combobox:
      - option "One" [selected]
    - button "Apply" [disabled]
    - button
  - link "Learn more":
    - /url: /b
  - link "Learn more":
    - /url: /b
  - link:
    - /url: /d
  - status: 12 results found
- contentinfo:
  - link "Privacy":
    - /url: /privacy
"""

EVIDENCE = {
    "title": "Flight status | Massport",
    "status": {
        "regions": [{"role": "status", "live": None, "text": "12 results found"}],
        "changes": [{"role": "status", "live": None, "text": "12 results found", "time": 900, "step": 1},
                    {"role": "status", "live": None, "text": "Loaded", "time": 100, "step": 0}],
        "silent": [{"text": "Showing Delta flights", "step": 1, "time": 950, "tag": "p", "id": "note", "visible": True},
                   {"text": "Hidden banner text", "step": 1, "time": 960, "tag": "div", "id": "", "visible": False},
                   {"text": "12 results found", "step": 1, "time": 970, "tag": "span", "id": "", "visible": True}],
    },
    "stateTrace": [{"step": {"click": "#apply"}, "status": {}}],
}


class Build(unittest.TestCase):
    def setUp(self):
        self.doc = transcript.build(SNAPSHOT, EVIDENCE, {"page": "/flights", "state": "Applied", "browser": "chromium"})

    def test_page_title_and_landmarks_in_order(self):
        self.assertEqual(self.doc["title"], "Flight status | Massport")
        self.assertEqual([(m["role"], m["name"]) for m in self.doc["landmarks"]],
                         [("banner", ""), ("navigation", "Main"), ("main", ""), ("form", "Find a flight"), ("contentinfo", "")])

    def test_heading_outline_flags_a_skipped_level_as_a_lead(self):
        h = self.doc["headings"]
        self.assertEqual([(x["level"], x["name"]) for x in h["items"]], [(1, "Flight status"), (3, "Filters"), (2, "Results")])
        self.assertEqual(h["skipped_levels"], [{"from": 1, "to": 3, "heading": "Filters"}])
        self.assertEqual(set(self.doc["leads"]) & {"1.3.1", "2.4.6"}, {"1.3.1", "2.4.6"})
        self.assertIn("skips a level", self.doc["leads"]["1.3.1"][0])

    def test_a_clean_outline_has_no_lead(self):
        doc = transcript.build("- main:\n  - heading \"A\" [level=1]\n  - heading \"B\" [level=2]\n  - heading \"C\" [level=3]\n",
                               {"title": "t"})
        self.assertEqual(doc["headings"]["skipped_levels"], [])
        self.assertNotIn("1.3.1", doc["leads"])

    def test_link_summary_counts_empty_names_and_duplicate_names_with_different_targets(self):
        links = self.doc["links"]
        self.assertEqual(links["count"], 7)
        self.assertEqual(links["empty"], 1)
        # "Learn more" goes to two places; the second pair of links to /b alone is not ambiguous.
        self.assertEqual(links["duplicate_names"], [{"name": "Learn more", "count": 3, "targets": 2}])

    def test_form_controls_have_roles_names_and_states(self):
        controls = {(c["role"], c["name"]): c for c in self.doc["controls"]}
        self.assertEqual(controls[("searchbox", "Airline")]["value"], "Delta")
        self.assertEqual(controls[("checkbox", "Nonstop")]["states"], ["checked"])
        self.assertIn(("combobox", ""), controls)  # no accessible name
        self.assertEqual(self.doc["buttons"], {"count": 2, "unnamed": 1})

    def test_live_region_events_map_to_announced_and_silent(self):
        events = self.doc["live"]["events"]
        announced = [e for e in events if e["kind"] == "announced" and e["step"] > 0]
        silent = [e for e in events if e["kind"] == "silent"]
        self.assertEqual([(e["text"], e["after"], e["region"]) for e in announced],
                         [("12 results found", "click #apply", "status")])
        # Only visible text outside a live region counts; text a live region already carried does not.
        self.assertEqual([(e["text"], e["element"]) for e in silent], [("Showing Delta flights", "p#note")])
        self.assertEqual(self.doc["live"]["announced_after_interaction"], 1)
        self.assertEqual(self.doc["live"]["silent_after_interaction"], 1)
        self.assertEqual(len(self.doc["leads"]["4.1.3"]), 2)
        self.assertIn("proposed pass lead", self.doc["leads"]["4.1.3"][0])

    def test_a_change_during_load_is_not_an_interaction_result(self):
        doc = transcript.build(SNAPSHOT, {"title": "t", "status": {"changes": [
            {"role": "status", "text": "Loaded", "time": 1, "step": 0}], "silent": []}})
        self.assertEqual(doc["live"]["announced_after_interaction"], 0)
        self.assertNotIn("4.1.3", doc["leads"])

    def test_text_is_labelled_and_reads_in_order(self):
        text = transcript.render_text(self.doc)
        self.assertTrue(text.startswith(transcript.LABEL.upper()))
        self.assertEqual(self.doc["label"], transcript.LABEL)
        order = self.doc["reading_order"]
        self.assertEqual(order[0], "banner landmark")
        self.assertIn("heading level 1, Flight status", order)
        self.assertIn("link, (no name)", order)
        self.assertIn("button, Apply, disabled", order)
        self.assertIn("status, 12 results found", order)
        self.assertLess(order.index("heading level 1, Flight status"), order.index("link, Privacy"))
        self.assertIn("After click #apply: \"12 results found\" changed in status: announced", text)
        self.assertIn("Skipped level: h1 to h3 before \"Filters\"", text)

    def test_without_a_snapshot_the_outline_comes_from_evidence_json_and_says_so(self):
        doc = transcript.build(None, {"title": "t", "headings": [{"text": "A", "level": 1}, {"text": "B", "level": 4}],
                                      "landmarks": [{"tag": "main", "role": None, "name": ""}],
                                      "links": [{"name": "", "text": "", "href": "/x"}]})
        self.assertIn("no ARIA snapshot", doc["source"])
        self.assertEqual(doc["headings"]["skipped_levels"][0]["to"], 4)
        self.assertEqual(doc["links"]["empty"], 1)
        self.assertEqual(doc["reading_order"], [])

    def test_speech_text_starts_with_the_spoken_label_and_skips_the_reading_order(self):
        spoken = transcript.speech_text(self.doc)
        self.assertTrue(spoken.startswith(transcript.SPOKEN_LABEL))
        self.assertIn("Heading level 1: Flight status.", spoken)
        self.assertNotIn("Privacy", spoken)

    def test_write_all_writes_beside_the_evidence(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "evidence" / "front" / "1-0" / "chromium"
            folder.mkdir(parents=True)
            (folder / "evidence.json").write_text(json.dumps(EVIDENCE))
            (folder / "aria-snapshot.txt").write_text(SNAPSHOT)
            (Path(tmp) / "run-meta.json").write_text(json.dumps({"coverage": [
                {"page": "/", "state": None, "browser": "chromium", "template": "front",
                 "folder": "evidence/front/1-0/chromium"}, {"page": "/x", "browser": "firefox"}]}))
            [entry] = transcript.write_all(tmp)
            self.assertEqual(entry["txt"], "evidence/front/1-0/chromium/transcript.txt")
            data = json.loads((folder / "transcript.json").read_text())
            self.assertEqual(data["label"], transcript.LABEL)
            self.assertEqual(data["page"], "/")
            self.assertIn("Landmarks (5)", (folder / "transcript.txt").read_text())


class Audio(unittest.TestCase):
    def make_run(self, tmp):
        for page, browser, name in (("/", "chromium", "a"), ("/", "firefox", "b"), ("/other", "chromium", "c")):
            folder = Path(tmp) / "checks" / "evidence" / name
            folder.mkdir(parents=True)
            (folder / "evidence.json").write_text(json.dumps(EVIDENCE))
            (folder / "aria-snapshot.txt").write_text(SNAPSHOT)
        (Path(tmp) / "checks" / "run-meta.json").write_text(json.dumps({"coverage": [
            {"page": "/", "state": None, "browser": "chromium", "template": "t", "folder": "evidence/a"},
            {"page": "/", "state": None, "browser": "firefox", "template": "t", "folder": "evidence/b"},
            {"page": "/other", "state": None, "browser": "chromium", "template": "u", "folder": "evidence/c"}]}))

    def test_only_the_named_pages_in_the_named_browser_are_voiced_and_each_clip_opens_with_the_label(self):
        import transcript_audio
        with tempfile.TemporaryDirectory() as tmp:
            self.make_run(tmp)
            found, missing = transcript_audio.clips(tmp, ["/"])
            self.assertEqual([f.name for f, _ in found], ["a"])
            self.assertEqual(missing, [])
            self.assertTrue(found[0][1].startswith(
                "Simulated reading of the page's accessibility data, not recorded from a screen reader."))
            self.assertEqual(transcript_audio.clips(tmp, ["/nope"])[1], ["/nope"])

    def test_audio_needs_pages_named(self):
        import transcript_audio
        with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
            transcript_audio.main(["some-run"])


class Linked(T.Base):
    def test_report_guide_and_leads_link_the_transcripts(self):
        root = Path(T.TMP.name)
        T.make_export(root)
        out = root / "run"
        checks = out / "checks"
        folder = checks / "evidence" / "front" / "1-0" / "chromium"
        folder.mkdir(parents=True)
        (folder / "evidence.json").write_text(json.dumps(EVIDENCE))
        (folder / "aria-snapshot.txt").write_text(SNAPSHOT)
        rows = T.check_rows("1.3.4") + [
            {"criterion": "4.1.3", "check": "status-message-silent", "browser": "chromium", "page": "/", "template": "front",
             "state": "Applied", "viewport": "1280x800", "result": "inconclusive",
             "evidence": json.dumps({"text": "Showing Delta flights"})}]
        (checks / "checks.json").write_text(json.dumps(rows))
        (checks / "run-meta.json").write_text(json.dumps({"motionEngine": "chromium", "coverage": [
            {"page": "/", "template": "front", "browser": "chromium", "state": None, "evidence": "captured",
             "folder": "evidence/front/1-0/chromium"}], "pages": [], "crashes": []}))
        transcript.write_all(checks)
        pages = root / "pages.json"
        pages.write_text(json.dumps(T.pages_doc()))
        assess.main(["--frog", str(root), "--pages", str(pages), "--checks", str(checks), "--out", str(out),
                     "--site", "demo", "--run-date", "2026-12-08", "--meta", "/nonexistent"])
        report = json.loads((out / "report.json").read_text())
        link = "checks/evidence/front/1-0/chromium/transcript.txt"
        self.assertEqual(report["transcripts"]["label"], transcript.LABEL)
        self.assertEqual(report["transcripts"]["items"][0]["txt"], link)
        rows = {r["id"]: r for r in report["criteria"]}
        for cid in ("1.3.1", "4.1.3"):
            self.assertEqual(rows[cid]["transcripts"][0]["txt"], link)
        self.assertTrue(any("heading outline skips a level" in x for x in rows["2.4.6"]["leads"]))
        self.assertTrue(any("no live region" in x for x in rows["4.1.3"]["leads"]))
        html = (out / "report.html").read_text()
        self.assertIn(f'<a href="{link}">/</a>', html)
        self.assertIn("What the browser exposes to assistive technology; not recorded from a screen reader", html)
        self.assertIn("measured in Chromium only", html)
        self.assertIn(link, (out / "expert-guide.html").read_text())


class StatusLeads(T.Base):
    """4.1.3 evidence from the browser checks' status-message rows: leads, never a fail or a pass."""

    def row(self, check, page="/f", **evidence):
        return {"criterion": "4.1.3", "check": check, "browser": "chromium", "page": page, "template": "f",
                "state": "Apply", "viewport": "1280x800", "result": "inconclusive", "evidence": json.dumps(evidence)}

    def reduce(self, rows):
        return T.run(checks=rows)[0]

    def criterion(self, report, cid="4.1.3"):
        return next(c for c in report["criteria"] if c["id"] == cid)

    def test_a_live_region_update_is_a_proposed_pass_lead_and_decides_nothing(self):
        report = self.reduce([self.row("status-message-live", text="12 results found")])
        row = self.criterion(report)
        self.assertEqual(row["status"], "needs_manual_check")
        self.assertTrue(any("proposed pass lead" in x for x in row["leads"]), row["leads"])
        self.assertFalse(any("inconclusive" in x for x in row["leads"]))
        self.assertFalse(report["root_causes"] and any(c.get("rule") == "status-message-live" for c in report["root_causes"]))

    def test_an_update_with_no_live_region_is_a_lead_a_person_decides(self):
        report = self.reduce([self.row("status-message-silent", text="12 results found")])
        row = self.criterion(report)
        self.assertEqual(row["status"], "needs_manual_check")
        self.assertTrue(any("no live region" in x and "a person decides" in x for x in row["leads"]), row["leads"])
        self.assertEqual(report["root_causes"], [])

    def test_status_checks_are_lead_checks(self):
        self.assertLessEqual({"status-message-live", "status-message-silent"}, C.LEAD_CHECKS)

    def test_the_benchmark_scores_a_planted_lead_by_check_and_flags_an_unplanted_one(self):
        answers = {"pages": [
            {"path": "/live", "failing": [], "clean": [], "leads": [
                {"check": "status-message-live", "criterion": "4.1.3", "element": "count", "match": "12 results"}]},
            {"path": "/silent", "failing": [], "clean": [], "leads": [
                {"check": "status-message-silent", "criterion": "4.1.3", "element": "count", "match": "12 results"}]}]}

        def row(page, check):
            return {"browser": "chromium", "page": page, "check": check, "criterion": "4.1.3", "state": "Apply",
                    "result": "inconclusive", "evidence": json.dumps({"text": "12 results found"})}

        right = benchmark.score(answers, [row("/live", "status-message-live"), row("/silent", "status-message-silent")], {})
        self.assertEqual(right["totals"], {"tp": 2, "fp": 0, "fn": 0, "leads": 0, "precision": 1.0, "recall": 1.0})
        # Before the detector: nothing found. A silent update reported as a live one is a miss and a false alarm.
        before = benchmark.score(answers, [row("/live", "status-message-live")], {})
        self.assertEqual((before["totals"]["tp"], before["totals"]["fn"]), (1, 1))
        wrong = benchmark.score(answers, [row("/live", "status-message-live"), row("/silent", "status-message-live")], {})
        self.assertEqual((wrong["totals"]["tp"], wrong["totals"]["fp"], wrong["totals"]["fn"]), (1, 1, 1))


class Motion(unittest.TestCase):
    def test_motion_checks_are_scored_in_the_motion_engine_only(self):
        answers = {"pages": [{"path": "/m", "failing": [
            {"check": "auto-moving-content", "criterion": "2.2.2", "element": "Carousel", "match": "Carousel"}], "clean": []}]}
        row = {"page": "/m", "check": "auto-moving-content", "criterion": "2.2.2", "state": None, "result": "fail",
               "evidence": json.dumps({"element": "Carousel"})}
        rows = [{**row, "browser": "chromium"}, {"browser": "firefox", "page": "/m", "check": "keyboard-coverage",
                                                  "criterion": "2.1.1", "state": None, "result": "pass", "evidence": "{}"}]
        everywhere = benchmark.score(answers, rows, {})
        self.assertEqual(everywhere["by_browser"]["firefox"]["fn"], 1)
        chromium_only = benchmark.score(answers, rows, {}, "chromium")
        self.assertNotIn("firefox", chromium_only["by_browser"])
        self.assertEqual(chromium_only["totals"]["tp"], 1)


if __name__ == "__main__":
    unittest.main()
