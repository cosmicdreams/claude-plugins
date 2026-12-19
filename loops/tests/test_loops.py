import json
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import loops  # noqa: E402

CONFIG = json.loads((Path(loops.PLUGIN) / "templates/loops.json").read_text())
PROJECT = {"name": "ACME", "slug": "acme", "workspace": "/tmp/acme", "repo": "example/acme",
           "reference": "/tmp/acme/worktrees/main", "prefixes": ["ACME"]}


def ev(etype, subject, when, **data):
    return loops.make_event(etype, subject, "acme", data, "test", when)


class EventTests(unittest.TestCase):
    def test_event_has_cloudevents_fields_and_stable_id(self):
        a = ev("pr.opened", "ACME-1", 1000, title="x")
        b = ev("pr.opened", "ACME-1", 1000, title="y")
        self.assertEqual(a["specversion"], "1.0")
        self.assertEqual(set(a) >= {"id", "source", "type", "subject", "time", "datacontenttype", "data"}, True)
        self.assertEqual(a["id"], b["id"])
        self.assertNotEqual(a["id"], ev("pr.merged", "ACME-1", 1000)["id"])
        self.assertEqual(a["data"]["project"], "acme")

    def test_jira_key_uses_only_the_project_prefixes(self):
        self.assertEqual(loops.jira_key("feature/acme-42-thing", ["ACME"]), "ACME-42")
        self.assertIsNone(loops.jira_key("fix(security): SA-CORE-2026-020", ["ACME"]))
        self.assertEqual(loops.unit_for(PROJECT, "feature/plain"), ("acme:feature/plain", None))
        self.assertEqual(loops.unit_for(PROJECT, "feature/x", "ACME-7: title"), ("ACME-7", "ACME-7"))


class ReduceTests(unittest.TestCase):
    def test_latest_event_places_the_unit_and_repeats_are_ignored(self):
        events = [ev("unit.picked", "ACME-1", 100), ev("pr.opened", "ACME-1", 300, title="Add thing"),
                  ev("proof.finished", "ACME-1", 200, held=False)]
        state = loops.reduce(events + events, CONFIG)
        unit = state["units"][0]
        self.assertEqual(len(state["units"]), 1)
        self.assertEqual((unit["loop"], CONFIG["loops"]["inner"][unit["step"]]["name"]), ("inner", "Review & CI"))
        self.assertEqual(unit["title"], "Add thing")

    def test_merged_unit_is_not_reopened_by_a_later_proof(self):
        events = [ev("pr.opened", "ACME-4", 100), ev("pr.merged", "ACME-4", 200),
                  ev("proof.finished", "ACME-4", 300, held=True)]
        unit = loops.reduce(events, CONFIG)["units"][0]
        self.assertEqual(CONFIG["loops"]["inner"][unit["step"]]["name"], "Merge")
        self.assertFalse(unit["held"])

    def test_held_closed_and_unplaced(self):
        events = [ev("proof.finished", "ACME-2", 100, held=True, detail="visual failed"),
                  ev("pr.opened", "acme:feature/gone", 100), ev("unit.closed", "acme:feature/gone", 200),
                  ev("weird.thing", "ACME-3", 100)]
        state = loops.reduce(events, CONFIG)
        self.assertEqual([u["unit"] for u in state["units"]], ["ACME-2"])
        self.assertTrue(state["units"][0]["held"])
        self.assertEqual(state["unplaced"], {"weird.thing": 1})
        text = loops.render(state, CONFIG)
        self.assertIn("HELD visual failed", text)
        self.assertIn("Unplaced event types: weird.thing", text)


class ImporterTests(unittest.TestCase):
    def test_github_open_merged_closed_and_window(self):
        now = time.time()
        def stamp(offset):
            return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now - offset))
        prs = [
            {"number": 1, "title": "ACME-5: open one", "headRefName": "feature/a", "state": "OPEN",
             "createdAt": stamp(500), "updatedAt": stamp(100), "mergedAt": None, "closedAt": None,
             "reviewDecision": "CHANGES_REQUESTED", "author": {"login": "dev"}, "url": "u1"},
            {"number": 2, "title": "merged", "headRefName": "feature/b", "state": "MERGED",
             "createdAt": stamp(500), "updatedAt": stamp(100), "mergedAt": stamp(100), "closedAt": stamp(100),
             "reviewDecision": "", "author": None, "url": "u2"},
            {"number": 3, "title": "dropped", "headRefName": "feature/c", "state": "CLOSED",
             "createdAt": stamp(500), "updatedAt": stamp(100), "mergedAt": None, "closedAt": stamp(100),
             "reviewDecision": "", "author": None, "url": "u3"},
            {"number": 4, "title": "old", "headRefName": "feature/d", "state": "OPEN",
             "createdAt": stamp(90000), "updatedAt": stamp(90000), "mergedAt": None, "closedAt": None,
             "reviewDecision": "", "author": None, "url": "u4"},
        ]
        events = loops.import_github(PROJECT, now - 3600, runner=lambda args: json.dumps(prs))
        state = loops.reduce(events, CONFIG)
        by = {u["unit"]: u for u in state["units"]}
        self.assertEqual(set(by), {"ACME-5", "acme:feature/b"})
        self.assertTrue(by["ACME-5"]["held"])
        self.assertEqual(CONFIG["loops"]["inner"][by["acme:feature/b"]["step"]]["name"], "Merge")

    def test_receipts_skip_health_runs_and_other_workspaces(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            tree = tmp / "acme/worktrees/feature-a"
            tree.mkdir(parents=True)
            subprocess.run(["git", "init", "-q", "-b", "feature/acme-9-a", str(tree)], check=True)
            runs = tmp / "runs"
            for name, state, status in [("r1", {"root": str(tree)}, "FAIL"),
                                        ("r2", {"root": str(tree), "all": True}, "FAIL"),
                                        ("r3", {"root": "/elsewhere/x"}, "PASS")]:
                (runs / name).mkdir(parents=True)
                (runs / name / "proof.json").write_text(json.dumps({"state": state, "status": status,
                                                                    "reason": "visual failed"}))
            project = dict(PROJECT, workspace=str(tmp / "acme"))
            events = loops.import_receipts(project, 0, runs=runs)
            self.assertEqual([(e["subject"], e["data"]["held"]) for e in events], [("ACME-9", True)])


if __name__ == "__main__":
    unittest.main()
