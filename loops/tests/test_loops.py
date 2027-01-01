import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import loops  # noqa: E402

CONFIG = json.loads((Path(loops.PLUGIN) / "templates/loops.json").read_text())
PROJECT = {"name": "ACME", "slug": "acme", "workspace": "/tmp/acme", "repo": "example/acme",
           "reference": "/tmp/acme/worktrees/main", "prefixes": ["ACME"]}


def ev(etype, subject, when, **data):
    return loops.make_event(etype, subject, "acme", data, "test", when)


class NextStep(unittest.TestCase):
    """Every unit has one next step and one owner (#217)."""

    def step(self, events, now=None):
        found = unit_of(events, now)["next"]
        self.assertIn(found["owner"], ("me", "loops", "nobody"))
        self.assertTrue(found["text"].endswith(".") and (found["link"] or found["command"] or found["kind"] == "done"), found)
        return found["owner"], found["kind"]

    def test_an_idle_branch_and_an_undrafted_finding_are_not_mine(self):
        picked = ev("unit.picked", "acme:fix/a", 100, branch="fix/a")
        self.assertEqual(self.step([picked], loops.seconds(picked["time"]) + 86400), ("nobody", "idle"))
        self.assertEqual(self.step([picked], loops.seconds(picked["time"]) + 60), ("loops", "active"))
        signal = ev("signal.received", "acme:sig", 100, detail="error spike")
        self.assertEqual(self.step([signal]), ("nobody", "undrafted"))

    def test_a_ticket_draft_is_my_yes_or_no_and_new_text_says_it_changed(self):
        first = ev("signal.received", "review:1", 100, draft={"title": "T", "body": "B"})
        again = ev("signal.received", "review:1", 200, draft={"title": "T", "body": "B2"})
        self.assertEqual(self.step([first]), ("me", "ticket"))
        self.assertNotIn("changed", unit_of([first])["next"]["text"])
        self.assertIn("changed", unit_of([first, again])["next"]["text"])

    def test_a_pull_request_is_mine_only_once_it_is_ready_or_sent_back(self):
        pr = dict(branch="fix/a", pr=7, url="https://example.com/pull/7", sha="a1")
        opened = ev("pr.opened", "ACME-1", 100, **pr)
        clean = ev("checks.updated", "ACME-1", 110, held=False, detail="merges cleanly", reason="merge conflict", **pr)
        green = ev("checks.updated", "ACME-1", 120, held=False, detail="green", **pr)
        failed = ev("checks.updated", "ACME-1", 130, held=True, detail="failing: phpunit", **pr)
        now = loops.seconds(green["time"]) + 60
        self.assertEqual(self.step([opened, clean], now), ("nobody", "waiting"))
        self.assertEqual(self.step([opened, clean, green], now), ("me", "merge"))
        self.assertEqual(self.step([opened, green, failed], now), ("me", "stopped"))  # the rework question
        self.assertEqual(self.step([opened, green, failed], now + 3 * 86400), ("loops", "held"))
        bare = dict(clean, data=dict(clean["data"], detail=loops.NO_CHECKS))
        self.assertEqual(self.step([opened, bare], now), ("me", "merge"))

    def test_work_loops_started_and_left_is_my_decision_as_its_notification_says(self):
        picked = ev("unit.picked", "acme#7", 100, key="acme#7", branch="feat/7-x")
        claimed = {"acme": {"key": "acme#7", "branch": "feat/7-x", "since": loops.seconds(picked["time"])}}
        late = loops.seconds(picked["time"]) + loops.STUCK_AFTER + 60
        config = loops.steps_config()
        found = loops.reduce([picked], config, late, claimed=claimed)["units"][0]["next"]
        self.assertEqual((found["owner"], found["kind"]), ("me", "stopped"))
        self.assertTrue(found["command"].endswith("pickup 'acme#7' --drop"), found["command"])
        self.assertEqual(loops.reduce([picked], config, late)["units"][0]["next"]["owner"], "nobody")

    def test_an_unapproved_ticket_is_my_yes_and_an_approved_one_is_loops(self):
        ranked = ev("unit.prioritized", "acme#7", 100, key="acme#7", priority="P1", detail="P1")
        config = dict(loops.steps_config(), pickup={"projects": {"acme": {}}})
        step = lambda **kw: loops.reduce([ranked], config, loops.seconds(ranked["time"]) + 60, **kw)["units"][0]["next"]
        self.assertEqual((step(unapproved=["acme#7"])["owner"], step(unapproved=["acme#7"])["kind"]), ("me", "approve"))
        self.assertEqual((step()["owner"], step()["kind"]), ("loops", "queued"))

    def test_a_hold_before_a_pull_request_is_an_agents_to_clear(self):
        failed = ev("proof.finished", "acme:fix/a", 100, branch="fix/a", status="FAIL", held=True)
        self.assertEqual(self.step([failed]), ("loops", "held"))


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
    def test_a_named_happening_keeps_its_id_at_any_time(self):
        a = loops.make_event("unit.picked", "ACME-1", "acme", {}, "x", 1000, ident="picked|acme|feature/a")
        b = loops.make_event("unit.picked", "ACME-1", "acme", {}, "y", 5000, ident="picked|acme|feature/a")
        self.assertEqual(a["id"], b["id"])
        self.assertNotEqual(a["id"], loops.make_event("unit.picked", "ACME-1", "acme", {}, "x", 1000,
                                                      ident="picked|acme|feature/b")["id"])

    def test_a_proof_seen_live_and_from_its_receipt_counts_once_preferring_live(self):
        backfill = ev("proof.finished", "ACME-1", 1000, branch="feature/a", status="FAIL", held=True, receipt="r1")
        live = ev("proof.finished", "ACME-1", 990, branch="feature/a", status="FAIL", held=True, receipt="r1",
                  live=True)
        other = ev("proof.finished", "ACME-1", 2000, branch="feature/a", status="PASS", held=False, receipt="r2")
        kept = loops.one_proof_per_receipt([backfill, live, other])
        self.assertEqual(kept, [live, other])
        self.assertEqual(loops.one_proof_per_receipt([backfill]), [backfill])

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
        unit = loops.reduce(events, CONFIG, now=1000)["units"][0]
        self.assertEqual(CONFIG["loops"]["inner"][unit["step"]]["name"], "Merge")
        self.assertFalse(unit["held"])

    def test_hook_events_join_the_unit_named_by_its_jira_key(self):
        events = [loops.make_event("unit.picked", "ACME-5", "acme", {"key": "ACME-5", "branch": "feature/ACME-5-x"},
                                   "test", 1),
                  loops.make_event("quick.checked", "acme:feature/ACME-5-x", "acme",
                                   {"branch": "feature/ACME-5-x", "status": "fail", "held": True}, "test", 2)]
        units = loops.reduce(events, CONFIG)["units"]
        self.assertEqual([(u["unit"], CONFIG["loops"]["inner"][u["step"]]["name"], u["held"]) for u in units],
                         [("ACME-5", "Edit", True)])

    def test_a_sub_project_takes_only_its_own_branches(self):
        config = dict(CONFIG, subprojects=[{"slug": "loops", "parent": "acme", "branch": "^fix/loops(?:$|[-/])"}])
        events = [ev("quick.checked", "acme:fix/loops-a", 100, branch="fix/loops-a"),
                  ev("quick.checked", "acme:fix/other", 100, branch="fix/other"),
                  ev("quick.checked", "acme:fix/loopsy", 100, branch="fix/loopsy")]
        units = {u["unit"]: u["project"] for u in loops.reduce(events, config)["units"]}
        self.assertEqual(units, {"loops:fix/loops-a": "loops", "acme:fix/other": "acme", "acme:fix/loopsy": "acme"})

    def test_a_signal_its_ticket_and_the_inner_work_are_one_unit(self):
        events = [ev("signal.received", "acme:sig-1", 100, title="Search is slow"),
                  ev("ticket.created", "acme:sig-1", 200, key="ACME-42"),
                  ev("unit.picked", "ACME-42", 300, key="ACME-42", branch="fix/acme-42", signal="acme:sig-1"),
                  ev("quick.checked", "acme:fix/acme-42", 400, branch="fix/acme-42")]
        state = loops.reduce(events, CONFIG)
        self.assertEqual([u["unit"] for u in state["units"]], ["ACME-42"])
        unit = state["units"][0]
        self.assertEqual([h["loop"] for h in unit["history"]], ["outer", "outer", "inner", "inner"])
        self.assertEqual(unit["title"], "Search is slow")
        self.assertEqual({r["unit"] for r in state["recent"]}, {"ACME-42"})

    def test_a_new_branch_for_the_same_key_starts_without_the_old_pr_gate_or_proof(self):
        events = [ev("unit.picked", "ACME-42", 100, key="ACME-42", branch="fix/search"),
                  ev("pr.opened", "ACME-42", 200, key="ACME-42", branch="fix/search", pr=512, url="https://x/512"),
                  ev("pr.allowed", "acme:fix/search", 150, branch="fix/search"),
                  ev("proof.finished", "acme:fix/search", 140, branch="fix/search", status="PASS"),
                  ev("unit.picked", "ACME-42", 300, key="ACME-42", branch="fix/mobile"),
                  ev("proof.finished", "acme:fix/mobile", 400, branch="fix/mobile", status="FAIL", held=True)]
        unit = loops.reduce(events, CONFIG)["units"][0]
        self.assertEqual(unit["refs"], {"branch": "fix/mobile"})
        self.assertIsNone(unit["gate"])
        self.assertEqual(unit["proof"]["status"], "FAIL")
        self.assertEqual(unit["attempt"], 2)
        self.assertEqual([h["branch"] for h in unit["history"]][-2:], ["fix/mobile", "fix/mobile"])

    def test_after_a_merge_a_new_branch_for_the_ticket_is_a_new_pass(self):
        events = [ev("unit.picked", "ACME-42", 100, key="ACME-42", branch="fix/search"),
                  ev("pr.merged", "ACME-42", 200, key="ACME-42", branch="fix/search", pr=512),
                  ev("proof.finished", "acme:fix/search", 250, branch="fix/search", status="PASS"),
                  ev("unit.picked", "ACME-42", 300, key="ACME-42", branch="fix/mobile"),
                  ev("proof.finished", "acme:fix/mobile", 400, branch="fix/mobile", status="FAIL", held=True)]
        unit = loops.reduce(events, CONFIG)["units"][0]
        self.assertEqual((unit["last"], unit["held"], unit["attempt"]), ("proof.finished", True, 2))
        self.assertEqual([h["type"] for h in unit["history"]],
                         ["unit.picked", "pr.merged", "unit.picked", "proof.finished"])

    def test_times_compare_as_times_not_text(self):
        events = [ev("proof.finished", "acme:fix/a", 1000, branch="fix/a", status="FAIL", held=True),
                  ev("proof.finished", "acme:fix/a", 1000.5, branch="fix/a", status="PASS")]
        unit = loops.reduce(events, CONFIG)["units"][0]
        self.assertEqual((unit["held"], unit["proof"]["status"]), (False, "PASS"))

    def test_more_activity_at_a_step_keeps_when_the_unit_entered_it(self):
        events = [ev("unit.picked", "acme:fix/a", 100, branch="fix/a"),
                  ev("quick.checked", "acme:fix/a", 200, branch="fix/a"),
                  ev("quick.checked", "acme:fix/a", 800, branch="fix/a")]
        unit = loops.reduce(events, CONFIG)["units"][0]
        self.assertEqual((unit["since"], unit["active"]), (events[1]["time"], events[2]["time"]))

    def test_recent_shows_only_what_the_rings_accepted(self):
        events = [ev("pr.merged", "ACME-1", 100, key="ACME-1", branch="fix/a"),
                  ev("proof.finished", "acme:fix/a", 200, branch="fix/a", status="FAIL", held=True)]
        state = loops.reduce(events, CONFIG, now=300)
        self.assertEqual([r["type"] for r in state["recent"]], ["pr.merged"])

    def test_history_keeps_sixty_events_and_counts_the_ones_it_dropped(self):
        events = [ev("quick.checked", "acme:fix/a", 100 + i, branch="fix/a", detail=str(i)) for i in range(61)]
        unit = loops.reduce(events, CONFIG)["units"][0]
        self.assertEqual((len(unit["history"]), unit["dropped"], unit["history"][0]["detail"]), (60, 1, "1"))

    def test_work_from_an_unlisted_project_still_gets_a_project_row(self):
        rows = loops.listed_projects({"acme": "ACME"}, {"acme"}, set(), [{"project": "inbox"}, {"project": "acme"}])
        self.assertEqual([(r["slug"], r["name"], r["inner"]) for r in rows],
                         [("acme", "ACME", True), ("inbox", "inbox", False)])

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


def at(seconds):
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(seconds))


def head(sha, when, source="mac/importer-worktrees", branch="fix/a"):
    return loops.make_event("head.observed", "acme:" + branch, "acme",
                            {"branch": branch, "sha": sha, "observed_at": at(when)}, source, when)


def unit_of(events, now=None):
    return loops.reduce(events, CONFIG, now=now)["units"][0]


class ObservedHeadTests(unittest.TestCase):
    """Rule 2.1 and 2.2: evidence counts only for the commit the branch is on."""

    def test_a_replayed_pass_for_an_old_commit_does_not_make_the_new_commit_proven(self):
        unit = unit_of([ev("quick.checked", "acme:fix/a", 100, branch="fix/a", sha="A", status="ok"),
                        ev("proof.finished", "acme:fix/a", 200, branch="fix/a", sha="A", status="FAIL", held=True),
                        ev("quick.checked", "acme:fix/a", 300, branch="fix/a", sha="B", status="ok"),
                        ev("proof.finished", "acme:fix/a", 400, branch="fix/a", sha="A", status="PASS")])
        self.assertEqual(unit["head"]["sha"], "B")
        self.assertFalse(unit["proof"]["current"])
        self.assertTrue(unit["held"])
        self.assertTrue(unit["history"][-1]["stale"])

    def test_a_live_proof_on_a_new_commit_is_current_and_its_hold_applies(self):
        unit = unit_of([head("A", 100),
                        ev("proof.finished", "acme:fix/a", 300, branch="fix/a", sha="B", status="FAIL", held=True,
                           live=True, observed_at=at(200))])
        self.assertEqual(unit["head"]["sha"], "B")
        self.assertTrue(unit["proof"]["current"])
        self.assertEqual([h["reason"] for h in unit["holds"]], ["proof"])

    def test_head_observed_advances_a_branch_and_belongs_to_no_step(self):
        state = loops.reduce([ev("unit.picked", "acme:fix/a", 50, branch="fix/a"), head("A", 100), head("B", 200)],
                             CONFIG)
        self.assertEqual(state["units"][0]["head"]["sha"], "B")
        self.assertEqual(state["unplaced"], {})
        self.assertEqual([r["type"] for r in state["recent"]], ["unit.picked"])
        self.assertEqual(state["units"][0]["last"], "unit.picked")

    def test_resets_are_each_observed_and_the_last_wins(self):
        events = [head("A", 100), ev("quick.checked", "acme:fix/a", 200, branch="fix/a", sha="B", status="ok"),
                  head("A", 300), ev("quick.checked", "acme:fix/a", 400, branch="fix/a", sha="B", status="ok")]
        self.assertEqual(len({e["id"] for e in events}), 4)
        unit = unit_of(events)
        self.assertEqual(unit["head"]["sha"], "B")

    def test_a_slow_live_proof_overtaken_by_a_newer_head_does_not_rewind_it(self):
        unit = unit_of([ev("unit.picked", "acme:fix/a", 50, branch="fix/a"), head("A", 100), head("B", 200),
                        ev("proof.finished", "acme:fix/a", 300, branch="fix/a", sha="A", status="PASS", live=True,
                           observed_at=at(150))])
        self.assertEqual(unit["head"]["sha"], "B")
        self.assertIsNone(unit["proof"])

    def test_a_late_proof_from_an_old_branch_does_not_revive_it(self):
        unit = unit_of([ev("unit.picked", "ACME-1", 100, key="ACME-1", branch="fix/one"),
                        ev("unit.picked", "ACME-1", 200, key="ACME-1", branch="fix/two"),
                        ev("proof.finished", "acme:fix/one", 300, branch="fix/one", status="FAIL", held=True)])
        self.assertEqual((unit["refs"]["branch"], unit["attempt"], unit["held"]), ("fix/two", 2, False))

    def test_without_an_observation_the_newest_evidence_counts(self):
        unit = unit_of([ev("proof.finished", "acme:fix/a", 100, branch="fix/a", status="FAIL", held=True)])
        self.assertIsNone(unit["head"])
        self.assertTrue(unit["held"] and unit["proof"]["current"])

    def test_holds_are_kept_per_reason(self):
        asked = ev("review.updated", "acme:fix/a", 100, branch="fix/a", held=True, detail="changes requested")
        passed = ev("quick.checked", "acme:fix/a", 200, branch="fix/a", status="ok")
        self.assertEqual([h["reason"] for h in unit_of([asked, passed])["holds"]], ["review"])
        approved = ev("review.updated", "acme:fix/a", 300, branch="fix/a", held=False, detail="approved")
        self.assertFalse(unit_of([asked, passed, approved])["held"])
        failed = ev("quick.checked", "acme:fix/a", 100, branch="fix/a", status="fail", held=True)
        self.assertFalse(unit_of([failed, passed])["held"])

    def test_a_second_pick_up_of_the_same_branch_is_not_a_return(self):
        # the live pick and the worktree importer's pick are one pick-up, not two visits.
        live = ev("unit.picked", "acme:fix/a", 100, branch="fix/a", title="fix/a")
        edit = ev("quick.checked", "acme:fix/a", 200, branch="fix/a", status="pass")
        imported = loops.make_event("unit.picked", "acme:fix/a", "acme", {"branch": "fix/a", "title": "fix/a"},
                                    "mac/importer-worktrees", 300)
        unit = unit_of([live, edit, imported])
        self.assertEqual([h["type"] for h in unit["history"]], ["unit.picked", "quick.checked"])
        self.assertEqual(unit["step"], 1)
        self.assertEqual(unit["since"], edit["time"])

    def test_a_pick_up_of_another_branch_still_starts_a_new_attempt(self):
        first = ev("unit.picked", "acme:ACME-1", 100, branch="fix/a", key="ACME-1")
        again = ev("unit.picked", "acme:ACME-1", 200, branch="fix/b", key="ACME-1")
        unit = unit_of([first, again])
        self.assertEqual(unit["attempt"], 2)
        self.assertEqual(unit["refs"]["branch"], "fix/b")

    def test_a_ticket_names_its_tracker_only_when_told(self):
        unit = unit_of([ev("signal.received", "acme:sig-1", 100, title="x"),
                        ev("ticket.created", "acme:sig-1", 200, key="gap-1", tracker="Jira")])
        self.assertEqual(unit["history"][-1]["tracker"], "Jira")
        self.assertNotIn("tracker", unit["history"][0])

    def test_the_stop_table_keeps_what_quick_check_sent(self):
        unit = unit_of([ev("quick.checked", "acme:fix/a", 100, branch="fix/a", status="ok", file="a.py",
                           checks=["Python compiles"], seconds=1.5, sha="A")])
        line = unit["history"][0]
        self.assertEqual((line["file"], line["checks"], line["seconds"], line["sha"]),
                         ("a.py", ["Python compiles"], 1.5, "A"))


class ImporterTests(unittest.TestCase):
    def test_github_open_merged_closed_and_window(self):
        now = time.time()
        def stamp(offset):
            return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now - offset))
        prs = [
            {"number": 1, "title": "ACME-5: open one", "headRefName": "feature/a", "state": "OPEN",
             "createdAt": stamp(500), "updatedAt": stamp(100), "mergedAt": None, "closedAt": None,
             "reviewDecision": "CHANGES_REQUESTED", "author": {"login": "dev"}, "url": "u1",
             "reviews": [{"id": "R1", "state": "CHANGES_REQUESTED", "submittedAt": stamp(200),
                          "commit": {"oid": "abc"}}]},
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
        events = loops.import_github(PROJECT, now - 3600, runner=lambda args: json.dumps(prs), threads=lambda *a: {})
        state = loops.reduce(events, CONFIG)
        by = {u["unit"]: u for u in state["units"]}
        self.assertEqual(set(by), {"ACME-5", "acme:feature/b"})
        self.assertTrue(by["ACME-5"]["held"])
        self.assertEqual(CONFIG["loops"]["inner"][by["acme:feature/b"]["step"]]["name"], "Merge")

    def test_reviews_keep_their_ids_and_an_approval_clears_the_hold(self):
        now = time.time()
        def stamp(offset):
            return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now - offset))
        def pr(updated, reviews):
            return [{"number": 7, "title": "ACME-7: x", "headRefName": "feature/x", "state": "OPEN",
                     "createdAt": stamp(900), "updatedAt": stamp(updated), "mergedAt": None, "closedAt": None,
                     "reviewDecision": "", "author": None, "url": "u7", "reviews": reviews}]
        asked = {"id": "R1", "state": "CHANGES_REQUESTED", "submittedAt": stamp(800), "commit": {"oid": "a1"}}
        first = loops.import_github(PROJECT, now - 3600, runner=lambda args: json.dumps(pr(700, [asked])), threads=lambda *a: {})
        again = loops.import_github(PROJECT, now - 3600, runner=lambda args: json.dumps(pr(100, [asked])), threads=lambda *a: {})
        reviews = lambda evs: [e for e in evs if e["type"] == "review.updated"]
        self.assertEqual([e["id"] for e in reviews(first)], [e["id"] for e in reviews(again)])
        self.assertEqual(reviews(first)[0]["data"]["sha"], "a1")
        approved = {"id": "R2", "state": "APPROVED", "submittedAt": stamp(300), "commit": {"oid": "a2"}}
        later = loops.import_github(PROJECT, now - 3600, runner=lambda args: json.dumps(pr(50, [asked, approved])), threads=lambda *a: {})
        self.assertEqual([e["data"]["held"] for e in reviews(later)], [True, False])
        comment = {"id": "R3", "state": "COMMENTED", "submittedAt": stamp(200), "commit": {"oid": "a2"}}
        self.assertEqual(len(reviews(loops.import_github(
            PROJECT, now - 3600, runner=lambda args: json.dumps(pr(50, [comment])), threads=lambda *a: {}))), 0)

    def test_fork_prs_are_ignored_and_a_close_needs_the_same_branch(self):
        now = time.time()
        stamp = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now - 100))
        def pr(number, title, branch, state, fork):
            return {"number": number, "title": title, "headRefName": branch, "state": state,
                    "createdAt": stamp, "updatedAt": stamp, "mergedAt": None,
                    "closedAt": stamp if state == "CLOSED" else None, "reviewDecision": "",
                    "author": None, "url": "u", "isCrossRepository": fork}
        prs = [pr(1, "ACME-7: real work", "feature/real", "OPEN", False),
               pr(2, "ACME-7: fork claims the key", "patch-1", "CLOSED", True),
               pr(3, "ACME-7: same key, other branch", "feature/other", "CLOSED", False)]
        events = loops.import_github(PROJECT, now - 3600, runner=lambda args: json.dumps(prs))
        self.assertNotIn(2, {e["data"]["pr"] for e in events})
        by = {u["unit"]: u for u in loops.reduce(events, CONFIG)["units"]}
        self.assertEqual(by["ACME-7"]["refs"]["pr"], 1)

    def test_merged_work_leaves_the_rings_after_three_days(self):
        now = time.time()
        events = [ev("pr.merged", "ACME-1", now - 4 * 86400, branch="a"), ev("pr.merged", "ACME-2", now - 3600, branch="b"),
                  ev("pr.opened", "ACME-3", now - 9 * 86400, branch="c")]
        units = {u["unit"] for u in loops.reduce(events, CONFIG, now=now)["units"]}
        self.assertEqual(units, {"ACME-2", "ACME-3"})  # open work stays however old

    def test_the_same_happening_under_two_names_counts_once(self):
        events = [ev("pr.opened", "acme:fix/a", 100, branch="fix/a"), ev("pr.opened", "ACME-9", 100, branch="fix/a", key="ACME-9")]
        units = loops.reduce(events, CONFIG, now=1000)["units"]
        self.assertEqual([u["unit"] for u in units], ["ACME-9"])
        self.assertEqual(len(units[0]["history"]), 1)

    def test_jira_key_found_in_the_pull_request_description(self):
        now = time.time()
        stamp = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now - 100))
        prs = [{"number": 9, "title": "fix(config): plain title", "body": "Fixes ACME-42.\n\nSee ACME-1 too.",
                "headRefName": "fix/plain", "state": "OPEN", "createdAt": stamp, "updatedAt": stamp,
                "mergedAt": None, "closedAt": None, "reviewDecision": "", "author": None, "url": "u"}]
        events = loops.import_github(PROJECT, now - 3600, runner=lambda args: json.dumps(prs))
        unit = loops.reduce(events, CONFIG)["units"][0]
        self.assertEqual(unit["key"], "ACME-42")  # the first key in the description

    def test_description_keys_never_come_from_bots_or_take_another_prs_key(self):
        now = time.time()
        stamp = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now - 100))
        def pr(number, title, branch, body, login):
            return {"number": number, "title": title, "body": body, "headRefName": branch, "state": "OPEN",
                    "createdAt": stamp, "updatedAt": stamp, "mergedAt": None, "closedAt": None,
                    "reviewDecision": "", "author": {"login": login}, "url": "u"}
        prs = [pr(1, "ACME-7: real work", "feature/ACME-7", "", "dev"),
               pr(2, "chore(deps): bump", "renovate/x", "Release notes mention ACME-8.", "renovate[bot]"),
               pr(3, "fix: other", "fix/other", "Related to ACME-7.", "dev")]
        events = loops.import_github(PROJECT, now - 3600, runner=lambda args: json.dumps(prs))
        by = {u["unit"]: u for u in loops.reduce(events, CONFIG)["units"]}
        self.assertEqual(by["ACME-7"]["refs"]["pr"], 1)
        self.assertIn("acme:renovate/x", by)
        self.assertIn("acme:fix/other", by)

    def test_latest_has_one_line_per_unit_and_units_keep_proof_gate_history(self):
        events = [ev("unit.picked", "ACME-1", 100, branch="a"), ev("quick.checked", "ACME-1", 200, branch="a"),
                  ev("proof.finished", "ACME-1", 300, branch="a", status="FAIL", held=True),
                  ev("pr.refused", "ACME-1", 400, branch="a", detail="failed proof", held=True),
                  ev("unit.picked", "ACME-2", 250, branch="b")]
        state = loops.reduce(events, CONFIG)
        self.assertEqual([r["unit"] for r in state["latest"]], ["ACME-1", "ACME-2"])
        self.assertEqual(state["latest"][0]["type"], "pr.refused")
        unit = {u["unit"]: u for u in state["units"]}["ACME-1"]
        self.assertEqual(unit["proof"]["status"], "FAIL")
        self.assertFalse(unit["gate"]["allowed"])
        self.assertEqual([h["type"] for h in unit["history"]],
                         ["unit.picked", "quick.checked", "proof.finished", "pr.refused"])

    def test_render_strips_control_characters(self):
        events = [loops.make_event("pr.opened", "acme:x", "acme",
                                   {"title": "ok\x1b]0;pwned\x07\x1b[2J", "pr": 9}, "test", 1)]
        text = loops.render(loops.reduce(events, CONFIG), CONFIG)
        self.assertNotRegex(text, "[\x00-\x08\x0b-\x1f\x7f-\x9f]")
        self.assertIn("ok", text)

    def test_a_new_commit_on_a_worktree_is_still_one_pick(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "repo"
            run = lambda *a, cwd=root: subprocess.run(["git", *a], cwd=cwd, check=True, capture_output=True)
            root.mkdir()
            run("init", "-q", "-b", "trunk")
            run("-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-q", "--allow-empty", "-m", "chore: a")
            tree = Path(tmp) / "ACME-9"
            run("worktree", "add", "-q", "-b", "feature/ACME-9-x", str(tree))
            project = dict(PROJECT, reference=str(root), workspace=tmp)
            first = [e["id"] for e in loops.import_worktrees(project, 0) if e["data"]["branch"] == "feature/ACME-9-x"]
            run("-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-q", "--allow-empty",
                "--date", "2030-01-01T00:00:00Z", "-m", "chore: b", cwd=tree)
            second = [e["id"] for e in loops.import_worktrees(project, 0) if e["data"]["branch"] == "feature/ACME-9-x"]
            self.assertEqual(len(first), 1)
            self.assertEqual(first, second)

    def test_workflows_install_pointed_at_the_stable_copy(self):
        with tempfile.TemporaryDirectory() as tmp:
            old = loops.INSTALL, loops.T3_WORKFLOWS
            loops.INSTALL, loops.T3_WORKFLOWS = Path(tmp) / "share", Path(tmp) / "t3"
            try:
                with mock.patch("sys.stdout"):
                    loops.install_workflows()
                text = (Path(tmp) / "t3/loops-import.ts").read_text()
            finally:
                loops.INSTALL, loops.T3_WORKFLOWS = old
            self.assertIn(str(Path(tmp) / "share/scripts/loops.py"), text)
            self.assertIn(sys.executable, text)
            self.assertNotIn("__PYTHON__", text)
            self.assertNotIn("__LOOPS__", text)
            self.assertNotIn("__T3__", text)
            self.assertTrue((Path(tmp) / "share/scripts/loops.py").exists())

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
                                                                    "reason": "visual failed",
                                                                    "branch": "feature/acme-9-a"}))
            project = dict(PROJECT, workspace=str(tmp / "acme"))
            events = loops.import_receipts(project, 0, runs=runs)
            self.assertEqual([(e["subject"], e["data"]["held"]) for e in events], [("ACME-9", True)])

    def test_backfilled_receipts_use_the_recorded_branch_or_exactly_one_match(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            repo = tmp / "acme/worktrees/main"
            repo.mkdir(parents=True)
            run = lambda *a: subprocess.run(["git", *a], cwd=repo, check=True, capture_output=True, text=True).stdout
            run("init", "-q", "-b", "trunk")
            run("-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-q", "--allow-empty", "-m", "chore: a")
            one = run("rev-parse", "HEAD").strip()
            run("branch", "feature/acme-1-one")
            run("-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-q", "--allow-empty", "-m", "chore: b")
            two = run("rev-parse", "HEAD").strip()
            run("branch", "feature/acme-2-x")
            run("branch", "feature/acme-3-y")
            runs = tmp / "runs"
            receipts = [("moved", {"head": two}, "feature/acme-7-old"), ("lone", {"head": one}, None),
                        ("twins", {"head": two}, None), ("none", {"head": "f" * 40}, None)]
            for name, state, branch in receipts:
                (runs / name).mkdir(parents=True)
                record = {"state": dict(state, root=str(repo)), "status": "PASS"}
                if branch:
                    record["branch"] = branch
                (runs / name / "proof.json").write_text(json.dumps(record))
            project = dict(PROJECT, workspace=str(tmp / "acme"), reference=str(repo))
            got = sorted((e["data"]["receipt"], e["data"]["branch"])
                         for e in loops.import_receipts(project, 0, runs=runs))
            self.assertEqual(got, [("lone", "feature/acme-1-one"), ("moved", "feature/acme-7-old")])

    def test_head_observed_from_worktrees_and_from_github_only_branches(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "repo"
            root.mkdir()
            run = lambda *a, cwd=root: subprocess.run(["git", *a], cwd=cwd, check=True, capture_output=True, text=True)
            run("init", "-q", "-b", "main")
            run("-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-q", "--allow-empty", "-m", "chore: a")
            run("worktree", "add", "-q", "-b", "feature/ACME-9-x", str(Path(tmp) / "t"))
            sha = run("rev-parse", "HEAD").stdout.strip()
            project = dict(PROJECT, reference=str(root), workspace=tmp)
            seen = [e for e in loops.import_worktrees(project, 0, heads={}) if e["type"] == "head.observed"]
            self.assertEqual([(e["data"]["branch"], e["data"]["sha"]) for e in seen], [("feature/ACME-9-x", sha)])
            current = {("acme", "feature/ACME-9-x"): {"sha": sha, "seen": {"mac/importer-worktrees": 1}}}
            again = [e for e in loops.import_worktrees(project, 0, heads=current) if e["type"] == "head.observed"]
            self.assertEqual(again, [])
            moved = {("acme", "feature/ACME-9-x"): {"sha": "other", "seen": {"mac/importer-worktrees": 1}}}
            back = [e for e in loops.import_worktrees(project, 0, heads=moved) if e["type"] == "head.observed"]
            self.assertNotEqual(back[0]["id"], seen[0]["id"])
            now = time.time()
            stamp = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now - 100))
            prs = [{"number": n, "title": "ACME-%d: x" % n, "headRefName": branch, "state": "OPEN", "createdAt": stamp,
                    "updatedAt": stamp, "mergedAt": None, "closedAt": None, "author": None, "url": "u",
                    "headRefOid": "remote%d" % n} for n, branch in [(9, "feature/ACME-9-x"), (8, "feature/ACME-8-y")]]
            events = loops.import_github(project, now - 3600, runner=lambda args: json.dumps(prs), heads={})
            self.assertEqual([(e["data"]["branch"], e["data"]["sha"]) for e in events if e["type"] == "head.observed"],
                             [("feature/ACME-8-y", "remote8")])
            known = {("acme", "feature/ACME-8-y"): {"sha": "remote8", "seen": {}}}
            events = loops.import_github(project, now - 3600, runner=lambda args: json.dumps(prs), heads=known)
            self.assertEqual([e for e in events if e["type"] == "head.observed"], [])


class UpdateTests(unittest.TestCase):
    """`update` and `setup` against a made-up home folder and a made-up launchctl."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.agents = self.home / "Library/LaunchAgents"
        self.agents.mkdir(parents=True)
        self.running = {loops.DASH_LABEL, loops.GATE_LABEL, loops.SENSE_LABEL}
        for label in self.running:
            (self.agents / (label + ".plist")).write_text("as it was")
        self.calls = []
        for name, value in {"HOME": self.home, "INSTALL": self.home / "share", "T3_WORKFLOWS": self.home / "t3",
                            "STATE": self.home / "state", "CONFIG": self.home / "config",
                            "DASH_TOKEN": self.home / "config/dashboard.token"}.items():
            self.enterContext(mock.patch.object(loops, name, value))
        self.enterContext(mock.patch.object(loops.subprocess, "run", self.launchctl))
        self.enterContext(mock.patch.object(loops.platform, "system", return_value="Darwin"))
        self.said = self.enterContext(mock.patch("builtins.print"))

    def launchctl(self, argv, **_):
        verb, label = argv[1], Path(argv[-1]).name.removesuffix(".plist")
        if verb != "print":
            self.calls.append((verb, label))
        known = label in self.running
        if verb == "bootout":
            self.running.discard(label)
        elif verb == "bootstrap":
            self.running.add(label)
        return subprocess.CompletedProcess(argv, 0 if known or verb == "bootstrap" else 113, "", "")

    def assert_installed_copy_matches(self):
        for name in ("scripts", "dashboard", "templates", "workflows"):
            for source in (loops.PLUGIN / name).rglob("*"):
                if source.is_file() and "__pycache__" not in source.parts:
                    self.assertEqual((loops.INSTALL / source.relative_to(loops.PLUGIN)).read_bytes(), source.read_bytes(), source)

    def test_update_copies_everything_and_only_restarts_services(self):
        (loops.INSTALL / "dashboard").mkdir(parents=True)
        (loops.INSTALL / "dashboard/index.html").write_text("an older version")
        loops.update(None)
        self.assert_installed_copy_matches()
        self.assertEqual(self.calls, [("bootout", loops.SENSE_LABEL), ("kickstart", loops.DASH_LABEL), ("kickstart", loops.GATE_LABEL)])
        self.assertEqual({p.stem: p.read_text() for p in self.agents.iterdir()},
                         {loops.DASH_LABEL: "as it was", loops.GATE_LABEL: "as it was"})

    def test_update_refuses_the_installed_copy_and_a_missing_install(self):
        with mock.patch.object(loops, "INSTALL", loops.PLUGIN), self.assertRaisesRegex(loops.LoopsError, "installed copy"):
            loops.update(None)
        self.running.clear()
        with self.assertRaisesRegex(loops.LoopsError, "run setup"):
            loops.update(None)
        self.assertFalse(loops.INSTALL.exists())
        self.assertEqual(self.calls, [])

    def test_setup_leaves_one_sensing_scheduler(self):
        config = dict(json.loads((loops.PLUGIN / "templates/loops.json").read_text()), sense={"ddev": True})
        loops.CONFIG.mkdir()
        (loops.CONFIG / "loops.json").write_text(json.dumps(config))
        done = subprocess.CompletedProcess([], 0, "", "")
        with mock.patch.object(loops, "nats", return_value=done), mock.patch.object(loops, "streams"), \
                mock.patch.object(loops.shutil, "which", return_value="/bin/ls"), mock.patch.object(loops.time, "sleep"):
            loops.setup(None)
        self.assert_installed_copy_matches()
        self.assertNotIn(loops.SENSE_LABEL, self.running)
        self.assertFalse((self.agents / (loops.SENSE_LABEL + ".plist")).exists())
        self.assertIn(loops.DASH_LABEL, self.running)
        self.assertTrue((loops.T3_WORKFLOWS / "loops-sense.ts").exists())


class JiraTests(unittest.TestCase):
    """Loops notices when Jira tickets change, and lets finished ones leave (#212)."""

    SITE = {"site": "example", "projects": ["ACME"]}
    NOW = loops.iso("2026-01-10T12:00:00+00:00").timestamp()

    def setUp(self):
        self.memory, self.calls, self.issues, self.changes = {}, [], [], []
        self.events = [ev("ticket.created", "ACME-1", self.NOW - 30 * 86400, key="ACME-1", title="Fix login")]

    def runner(self, argv):
        self.calls.append(argv)
        words = " ".join(argv[3:])
        if words.startswith("whoami"):
            return json.dumps({"data": {"accountId": "me"}})
        if words.startswith("jira workitem changelog query"):
            return json.dumps({"data": self.changes})
        assert words.startswith("jira workitem query"), words  # nothing else, so nothing is written
        return json.dumps({"data": {"issues": self.issues}})

    def issue(self, key="ACME-1", done=False, assignee="me", comments=(), created="2025-12-01T00:00:00.000+0000"):
        return {"key": key, "summary": "Fix login", "url": "https://example.atlassian.net/browse/" + key,
                "status": {"name": "Done" if done else "Open", "statusCategory": {"key": "done" if done else "new"}},
                "assignee": {"accountId": assignee, "displayName": assignee.title()},
                "creator": {"accountId": "sam", "displayName": "Sam"}, "created": created,
                "updated": "2026-01-10T11:59:00.000+0000",
                "comment": {"total": len(comments), "comments": [
                    {"id": str(ident), "author": {"accountId": who, "displayName": who.title()}, "body": "secret words",
                     "created": loops.dt.datetime.fromtimestamp(self.NOW + offset, loops.dt.timezone.utc).isoformat()}
                    for ident, who, offset in comments]}}

    def check(self, now=None):
        """One scheduled run: what is new is stored, as cmd_sense does."""
        units = loops.reduce(self.events, CONFIG, self.NOW)["units"]
        known = {e["id"] for e in self.events}
        found = loops.import_jira(self.SITE, self.memory, units, {"ACME": "acme"}, self.runner, now or self.NOW)
        fresh = [e for e in found if e["id"] not in known]
        self.events += fresh
        return fresh

    def units(self):
        return {u["unit"]: u for u in loops.reduce(self.events, CONFIG, self.NOW + 900)["units"]}

    def test_a_teammates_comment_waits_for_me_once_and_keeps_no_text(self):
        self.issues = [self.issue(comments=[(1, "sam", -60)])]
        self.assertEqual([e["type"] for e in self.check()], ["ticket.commented", "ticket.changed"])
        self.assertEqual(self.check(self.NOW + 300), [])
        unit = self.units()["ACME-1"]
        self.assertEqual((unit["next"]["owner"], unit["next"]["kind"], unit["ticket"]),
                         ("me", "comment", {"status": "Open", "assignee": "Me"}))
        self.assertEqual(unit["next"]["link"], "https://example.atlassian.net/browse/ACME-1?focusedCommentId=1")
        self.assertEqual([h["detail"] for h in unit["history"]].count("Sam commented"), 1)
        self.assertNotIn("secret words", json.dumps(self.events))

    def test_my_own_comment_raises_nothing_and_answers_theirs(self):
        self.issues = [self.issue(comments=[(2, "me", -60)])]
        self.check()
        self.assertNotEqual(self.units()["ACME-1"]["next"]["owner"], "me")
        self.issues = [self.issue(comments=[(3, "sam", 100)])]
        self.check(self.NOW + 300)
        self.assertEqual(self.units()["ACME-1"]["next"]["owner"], "me")
        self.issues = [self.issue(comments=[(3, "sam", 100), (4, "me", 400)])]
        self.check(self.NOW + 600)
        self.assertNotEqual(self.units()["ACME-1"]["next"]["owner"], "me")

    def test_a_finished_ticket_leaves_the_rings_even_with_a_branch(self):
        self.events.append(ev("unit.picked", "ACME-1", self.NOW - 20 * 86400, key="ACME-1", branch="fix/ACME-1"))
        self.issues = [self.issue(done=True)]
        self.assertEqual([e["type"] for e in self.check()], ["unit.closed"])
        self.assertIn("key in (ACME-1)", self.calls[-1][self.calls[-1].index("--jql") + 1])  # whatever its age
        self.assertEqual(self.units(), {})
        self.assertEqual(self.memory["example"]["keys"], [])

    def test_only_a_ticket_someone_else_newly_gave_me_appears(self):
        assigned = lambda who, when: [{"id": "9", "author": {"accountId": who, "displayName": who.title()},
                                       "created": when, "items": [{"fieldId": "assignee", "to": "me"}]}]
        self.issues = [self.issue("ACME-2")]
        for changes in (assigned("me", "2026-01-10T11:00:00+00:00"), assigned("sam", "2025-11-01T00:00:00+00:00")):
            self.changes = changes
            self.check()
            self.assertNotIn("ACME-2", self.units())
        self.changes = assigned("sam", "2026-01-10T11:58:00+00:00")
        self.check(self.NOW + 300)
        unit = self.units()["ACME-2"]
        self.assertEqual((unit["loop"], unit["next"]["kind"], unit["next"]["owner"]), ("outer", "assigned", "me"))
        self.issues = [self.issue("ACME-2", assignee="lee")]
        self.issues[0]["updated"] = "2026-01-10T12:04:00.000+0000"
        self.check(self.NOW + 600)
        self.assertNotEqual(self.units()["ACME-2"]["next"]["owner"], "me")

    def test_the_next_check_reaches_back_to_the_last_good_one(self):
        self.memory = {"example": {"checked": self.NOW - 8 * 3600, "me": "me", "keys": ["ACME-1"]}}
        self.check()
        self.assertEqual(self.calls[0][self.calls[0].index("--jql") + 1],
                         "updated >= -486m AND (assignee = currentUser() OR key in (ACME-1))")

    def test_an_unreachable_site_is_a_failed_source_and_keeps_its_last_good_time(self):
        self.memory = {"example": {"checked": 5.0, "me": "me", "keys": []}}

        def down(argv):
            raise subprocess.CalledProcessError(1, argv[:3], '{"error": {"message": "No login profile"}}', "")
        found, runs = loops.run_sources([(loops.JIRA_SOURCE, lambda: loops.import_jira(
            self.SITE, self.memory, [], {}, down, self.NOW))])
        self.assertEqual((found, runs[0]["data"]["failed"]), ([], True))
        self.assertEqual(runs[0]["data"]["error"], "example: No login profile")
        self.assertEqual(self.memory["example"]["checked"], 5.0)


class SourceHealthTests(unittest.TestCase):
    """4.1: a quiet source and a broken one never look the same."""

    def test_a_quiet_source_reads_zero_found(self):
        _, runs = loops.run_sources([("mac/sense-health", lambda: [])])
        self.assertEqual((runs[0]["data"]["found"], runs[0]["data"]["failed"]), (0, False))

    def test_a_failing_gh_turns_the_source_red_not_zero_found(self):
        with tempfile.TemporaryDirectory() as tmp:
            stub = Path(tmp) / "gh"
            stub.write_text("#!/bin/sh\necho 'HTTP 401: Bad credentials' >&2\nexit 1\n")
            stub.chmod(0o755)
            with mock.patch.dict("os.environ", {"PATH": tmp + ":/usr/bin:/bin"}):
                _, runs = loops.run_sources([("mac/importer-github", lambda: loops.import_github(PROJECT, 0))])
        self.assertTrue(runs[0]["data"]["failed"])
        self.assertIn("Bad credentials", runs[0]["data"]["error"])
        with self.assertRaises(subprocess.CalledProcessError):
            loops.run_text(["/bin/sh", "-c", "exit 3"])

    def test_a_source_stopped_for_three_ticks_is_red_and_never_unplaced(self):
        old = loops.ran("mac/sense-slack", 2, [])
        old["time"] = at(1000)
        listed = loops.sources([old], CONFIG, now=1000 + 3 * 300 + 1)
        self.assertTrue(listed[0]["failed"])
        self.assertIn("no run for 15 minutes", listed[0]["error"])
        self.assertFalse(loops.sources([old], CONFIG, now=1100)[0]["failed"])
        self.assertEqual(loops.reduce([old], CONFIG)["unplaced"], {})

    def test_waiting_counts_by_the_detector_that_found_it(self):
        events = [loops.make_event("signal.received", "acme:sig-1", "acme", {"title": "x"}, "mac/sense-health", 100),
                  loops.make_event("signal.diagnosed", "acme:sig-1", "acme", {"detail": "y"}, "workshop", 200)]
        state = loops.reduce(events, CONFIG)
        self.assertEqual(state["units"][0]["origin_source"], "mac/sense-health")
        rows = {d["source"]: d for d in loops.detectors(events, dict(CONFIG, sense={"health": True}), state)}
        self.assertEqual(rows["mac/sense-health"]["waiting"], 1)


class ChecksTests(unittest.TestCase):
    """4.4: CI results and merge conflicts hold a unit, for its current commit only."""

    def pr(self, sha, rollup, mergeable="MERGEABLE"):
        stamp = at(time.time() - 60)
        return {"number": 9, "title": "ACME-9: x", "headRefName": "fix/a", "state": "OPEN", "createdAt": stamp,
                "updatedAt": stamp, "mergedAt": None, "closedAt": None, "author": None, "url": "u",
                "headRefOid": sha, "statusCheckRollup": rollup, "mergeable": mergeable}

    def checks(self, pr):
        return [e for e in loops.import_github(PROJECT, 0, runner=lambda a: json.dumps([pr])) if e["type"] == "checks.updated"]

    def test_failing_checks_hold_and_green_on_the_current_head_clears(self):
        red = self.checks(self.pr("B", [{"name": "phpunit", "status": "COMPLETED", "conclusion": "FAILURE",
                                         "completedAt": at(time.time() - 50)}]))
        self.assertEqual([(e["data"]["held"], e["data"]["detail"]) for e in red if not e["data"].get("reason")],
                         [(True, "failing: phpunit")])
        self.assertEqual(self.checks(self.pr("B", [{"name": "phpunit", "status": "IN_PROGRESS"}]))[0]["data"]["reason"],
                         "merge conflict")  # nothing about checks until they finish
        green_old = loops.make_event("checks.updated", "ACME-9", "acme", {"branch": "fix/a", "sha": "A", "held": False},
                                     "x", time.time() - 10)
        green_new = loops.make_event("checks.updated", "ACME-9", "acme", {"branch": "fix/a", "sha": "B", "held": False},
                                     "x", time.time() - 5)
        observed = loops.make_event("head.observed", "ACME-9", "acme",
                                    {"branch": "fix/a", "sha": "B", "observed_at": at(time.time() - 55)}, "x",
                                    time.time() - 55)
        still = loops.reduce([observed] + red + [green_old], CONFIG)["units"][0]
        self.assertEqual([h["reason"] for h in still["holds"]], ["checks"])
        cleared = loops.reduce([observed] + red + [green_old, green_new], CONFIG)["units"][0]
        self.assertFalse(cleared["held"])

    def test_a_merge_conflict_is_its_own_hold(self):
        events = self.checks(self.pr("B", [{"name": "lint", "status": "COMPLETED", "conclusion": "SUCCESS",
                                            "completedAt": at(time.time() - 50)}], mergeable="CONFLICTING"))
        unit = loops.reduce(events, CONFIG)["units"][0]
        self.assertEqual([h["reason"] for h in unit["holds"]], ["merge conflict"])


class OuterPathTests(unittest.TestCase):
    """5.1: one Loop health finding, from signal to picked work, and a dismissed one."""

    def finding(self, folder, failing):
        report = Path(folder) / "health-1"
        report.mkdir()
        (report / "report.json").write_text(json.dumps({"healthy": False, "checks": [
            {"name": n, "statuses": ["FAIL"]} for n in failing] + [{"name": "ok", "statuses": ["PASS"]}]}))
        return loops.make_event("signal.received", "health:health-1", "acme",
                                {"title": "Loop health on main: 2 checks not passing", "ref": str(report)},
                                "mac/sense-health", 100)

    def run_path(self, tmp, failing, project=None, answer="P1", steps=("diagnose", "draft", "create")):
        events, calls = [self.finding(tmp, failing)], []
        def runner(argv):
            calls.append(argv)
            return "https://github.com/example/acme/issues/181\n" if argv[0] == "gh" else '{"data": {"key": "ACME-42"}}'
        workshop = {"integrations": {"jira": {"servers": [{"site": "acme-site", "projects": ["ACME"]}]}}}
        real = loops.load_json
        with mock.patch.object(loops, "publish", events.append), mock.patch.object(loops, "steps_config", lambda: CONFIG), \
                mock.patch.object(loops, "projects", lambda: [project or PROJECT]), \
                mock.patch.object(loops, "STATE", Path(tmp) / "state"), \
                mock.patch.object(loops, "load_json", lambda path, *d: workshop if path == loops.WORKSHOP else real(path, *d)):
            out = [loops.outer_step(action, "health:health-1", answer, runner, loops.reduce(events, CONFIG)) for action in steps]
            if out[0]["disposition"] == "ticket" and "draft" in steps:
                out.append(Path(loops.approval_report([out[1]])).read_text())
        return events, calls, out

    def test_nothing_is_filed_before_a_yes(self):
        with tempfile.TemporaryDirectory() as tmp:
            events, calls, out = self.run_path(tmp, ["visual mobile", "unit"], steps=("diagnose", "draft"))
            _, dismissed_calls, dismissed = self.run_path(tempfile.mkdtemp(dir=tmp), ["unit"], steps=("diagnose", "dismiss"))
        self.assertEqual((calls, dismissed_calls, dismissed[1]["disposition"]), ([], [], "dismiss"))
        self.assertEqual([e["type"] for e in events], ["signal.received", "signal.diagnosed"])
        self.assertIn("Would go to Jira ACME (Bug) as P2.", out[-1])
        self.assertIn("- visual mobile: failed 1 of 1 runs", out[-1])
        self.assertNotIn(tmp, out[1]["body"])  # a client may read it: no folder on this machine

    def test_an_approved_finding_is_filed_once_in_jira_then_becomes_inner_work(self):
        with tempfile.TemporaryDirectory() as tmp:
            events, calls, out = self.run_path(tmp, ["visual mobile", "unit"])
            again = self.run_path(tempfile.mkdtemp(dir=tmp), ["unit"], steps=("diagnose", "create", "create"))
        self.assertEqual((out[2]["key"], out[2]["priority"], out[2]["url"]), ("ACME-42", "P1", "https://acme-site.atlassian.net/browse/ACME-42"))
        self.assertEqual((len(calls), calls[0][:5], len(again[1])), (1, ["twg", "--site", "acme-site", "jira", "workitem"], 1))
        events.append(loops.make_event("unit.picked", "ACME-42", "acme", {"key": "ACME-42", "branch": "fix/acme-42"}, "x", time.time() + 10))
        state = loops.reduce(events, CONFIG)
        self.assertEqual(len(state["units"]), 1)
        unit = state["units"][0]
        self.assertEqual((unit["unit"], unit["loop"], unit["origin_source"]), ("ACME-42", "inner", "mac/sense-health"))
        self.assertEqual([h["type"] for h in unit["history"]],
                         ["signal.received", "signal.diagnosed", "ticket.created", "unit.prioritized", "unit.picked"])
        self.assertEqual(unit["history"][2]["tracker"], "Jira")

    DRAFT = {"title": "Packets are public", "body": "Follows ACME-7.\n\nDone when they are not.", "type": "Chore", "priority": "P1"}

    def reviewed(self, data, source="mac/thread", when=100):
        return loops.make_event("signal.received", "review:1", "acme", dict({"title": "Packets are public"}, **data), source, when)

    def test_a_reviewed_finding_with_a_draft_is_asked_about_then_filed_as_written(self):
        events, calls = [self.reviewed({"draft": self.DRAFT})], []
        def runner(argv):  # twg repeats the request, and this description names another ticket
            calls.append(argv)
            return json.dumps({"request": {"description": argv[argv.index("--description") + 1]}, "data": {"key": "ACME-42"}})
        workshop = {"integrations": {"jira": {"servers": [{"site": "acme-site", "projects": ["ACME"]}]}}}
        real = loops.load_json
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(loops, "publish", events.append), \
                mock.patch.object(loops, "steps_config", lambda: CONFIG), mock.patch.object(loops, "projects", lambda: [PROJECT]), \
                mock.patch.object(loops, "STATE", Path(tmp)), \
                mock.patch.object(loops, "load_json", lambda path, *d: workshop if path == loops.WORKSHOP else real(path, *d)):
            state = loops.reduce(events, CONFIG)
            self.assertEqual([(u["subject"], u["need"]) for u in loops.outer_units(state)], [("review:1", "decide")])
            draft = loops.outer_step("draft", "review:1", state=state)
            self.assertEqual((draft["where"], draft["priority"], draft["body"]), ("Jira ACME (Chore)", "P1", self.DRAFT["body"]))
            self.assertEqual(calls, [])
            later = loops.reduce(events + [self.reviewed({"draft": dict(self.DRAFT, body="Something else.")}, "mac/other", 200)], CONFIG)
            for swapped, digest in ((later, draft["digest"]), (state, None)):  # never a text nobody approved
                self.assertIn("changed", loops.outer_step("create", "review:1", "P2", runner, swapped, digest))
            self.assertEqual((calls, len(events)), ([], 1))
            made = loops.outer_step("create", "review:1", "P2", runner, state, draft["digest"])
        self.assertEqual((made["key"], calls[0][calls[0].index("--type") + 1]), ("ACME-42", "Chore"))
        after = loops.reduce(events, CONFIG)
        self.assertEqual([(u["unit"], u["need"]) for u in after["units"]], [("ACME-42", None)])

    def test_a_signal_without_a_usable_draft_says_it_needs_one(self):
        for data in ({}, {"draft": {"title": "t", "body": " "}}, {"draft": dict(self.DRAFT, priority="high")},
                     {"draft": dict(self.DRAFT, type="Bug) as P0.\n\n## 2. Safe")}, {"draft": "text"}):
            with mock.patch.object(loops, "steps_config", lambda: CONFIG):
                state = loops.reduce([self.reviewed(data)], CONFIG)
                self.assertEqual((state["units"][0]["need"], loops.outer_units(state)), ("draft", []))

    def test_a_bad_draft_is_refused_when_it_is_sent(self):
        args = lambda draft, project="acme": mock.Mock(type="signal.received", subject="review:1", project=project, source="x",
                                                       data=json.dumps({"draft": draft}))
        sent = []
        with mock.patch.object(loops, "publish", sent.append), mock.patch.object(loops, "steps_config", lambda: CONFIG), \
                mock.patch.object(loops, "projects", lambda: [dict(PROJECT, prefixes=[])]):
            for bad in (args({"title": "no body"}), args(self.DRAFT, "nobody")):
                with self.assertRaises(loops.LoopsError):
                    loops.cmd_emit(bad)
            self.assertEqual(sent, [])
            with mock.patch("builtins.print"):
                loops.cmd_emit(args(self.DRAFT))
        self.assertEqual(len(sent), 1)

    def test_a_body_cannot_pose_as_another_entry_on_the_approval_page(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(loops, "STATE", Path(tmp)):
            page = Path(loops.approval_report([{"title": "Real", "where": "Jira ACME (Bug)", "priority": "P2",
                                                "body": "Text.\n\n## 2. Fake\n\nWould go to nowhere."}])).read_text()
        self.assertEqual([line for line in page.splitlines() if line.startswith("#")], ["# 1 ticket to decide", "## 1. Real"])

    def test_only_the_new_ticket_s_key_counts(self):
        answer = lambda data: json.dumps({"request": {"summary": "after ACME-7"}, "data": data})
        self.assertEqual(loops.created_key(answer({"issue": {"key": "ACME-42", "fields": {"parent": {"key": "ACME-7"}}}}), "ACME"), "ACME-42")
        for unclear in (answer({}), answer({"text": "ACME-7"}), answer([{"key": "ACME-7"}, {"key": "ACME-8"}]), "ACME-7 created", "[]"):
            self.assertIsNone(loops.created_key(unclear, "ACME"))

    def test_tooling_goes_to_github_and_its_number_names_the_branch(self):
        with tempfile.TemporaryDirectory() as tmp:
            events, calls, out = self.run_path(tmp, ["unit"], dict(PROJECT, prefixes=[]))
        self.assertEqual((calls[0][:5], out[2]["key"]), (["gh", "issue", "create", "--repo", "example/acme"], "acme#181"))
        self.assertTrue(calls[0][-1].endswith("Priority: P1"))  # the approved one, where a person reads it
        events.append(loops.make_event("unit.picked", "acme:fix/181-unit", "acme", {"branch": "fix/181-unit"}, "x", time.time() + 10))
        self.assertEqual([(u["unit"], u["loop"]) for u in loops.reduce(events, CONFIG)["units"]], [("acme#181", "inner")])

    def test_two_projects_with_the_same_report_name_get_their_own_tickets(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(loops, "STATE", Path(tmp)):
            made = [loops.create_ticket({"project": p, "subject": "health:1", "title": "t", "body": "b",
                                         "tracker": {"kind": "github", "repo": "example/" + p}},
                                        lambda argv: "https://github.com/%s/issues/5" % argv[4])[0] for p in ("one", "two", "one")]
        self.assertEqual(made, ["one#5", "two#5", "one#5"])

    def test_a_finding_that_went_stale_while_the_question_waited_is_not_filed(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(loops, "outdated", side_effect=["", "older than 3 days"]):
            events, calls, out = self.run_path(tmp, ["unit"], steps=("diagnose", "create"))
        self.assertEqual((calls, out[1]["disposition"]), ([], "dismiss"))

    def test_a_dismissed_finding_leaves_and_counts_for_its_detector(self):
        with tempfile.TemporaryDirectory() as tmp:
            events, calls, out = self.run_path(tmp, [], steps=("diagnose",))
        self.assertEqual((out[0]["disposition"], calls), ("dismiss", []))
        state = loops.reduce(events, CONFIG)
        self.assertEqual((state["units"], state["unplaced"], state["dismissed"]), ([], {}, ["mac/sense-health"]))
        rows = {d["source"]: d for d in loops.detectors(events, dict(CONFIG, sense={"health": True}), state)}
        self.assertEqual((rows["mac/sense-health"]["dismissed"], rows["mac/sense-health"]["waiting"]), (1, 0))


if __name__ == "__main__":
    unittest.main()


class SenseTests(unittest.TestCase):
    def test_slack_matching_messages_become_signals_in_sense(self):
        msgs = {"messages": [
            {"ts": "1700000000.000100", "content": "[drover] New error: Boom\nProject: acme | Env: production"},
            {"ts": "1700000001.000200", "content": "loop acme: the search page is slow"},
            {"ts": "1700000002.000300", "content": "lunch?"},
            {"ts": "1700000003.000400", "content": "loop nobody: unknown project goes to the inbox"}]}
        source = {"workspace": "acme", "channel": "D1", "match": r"^(loop\b|\[drover\])"}
        seen = []
        def runner(argv):
            seen.append(argv)
            return json.dumps(msgs)
        events = loops.import_slack(source, 1699999999, {"acme"}, runner=runner)
        self.assertEqual([e["data"]["project"] for e in events], ["acme", "acme", "inbox"])
        self.assertIn("--oldest", seen[0])
        self.assertEqual(events[1]["data"]["url"], "https://acme.slack.com/archives/D1/p1700000001000200")
        state = loops.reduce(events + events, CONFIG)
        self.assertEqual({(u["loop"], CONFIG["loops"]["outer"][u["step"]]["name"]) for u in state["units"]},
                         {("outer", "Sense")})
        self.assertEqual(len(state["units"]), 3)

    def test_ddev_errors_only_from_running_enrolled_sites_once_per_error(self):
        sites = {"raw": [{"name": "acme-fix", "status": "running", "approot": "/w/acme/worktrees/fix"},
                         {"name": "acme-old", "status": "stopped", "approot": "/w/acme/worktrees/old"},
                         {"name": "other", "status": "running", "approot": "/w/other"}]}
        log = "\n".join([
            "2026-12-19T10:00:00Z web: PHP Fatal error: Uncaught Error in /var/www/a.php:12",
            "2026-12-19T10:05:00Z web: PHP Fatal error: Uncaught Error in /var/www/a.php:13",
            "2026-12-19T10:06:00Z web: GET /index.php 200"])
        calls = []
        def runner(argv, cwd=None):
            calls.append((argv[:2], cwd))
            return json.dumps(sites) if argv[1] == "list" else log
        with mock.patch.object(loops.time, "time", return_value=1797675000):
            events = loops.import_ddev([{"workspace": "/w/acme", "slug": "acme"}], runner=runner)
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["data"]["project"], "acme")
        self.assertEqual([c for c in calls if c[0] == ["ddev", "logs"]], [(["ddev", "logs"], "/w/acme/worktrees/fix")])
        with mock.patch.object(loops.time, "time", return_value=1797761400):
            again = loops.import_ddev([{"workspace": "/w/acme", "slug": "acme"}], runner, history=events)
        self.assertEqual(again, [])

    def ddev_signals(self, rows, now=1800000000, history=()):
        sites = {"raw": [{"name": "example", "status": "running", "approot": "/tmp/example/work"}]}
        def runner(argv, cwd=None):
            return json.dumps(sites) if argv[1] == "list" else "\n".join(
                f"{at(stamp)} {message}" for stamp, message in rows)
        with mock.patch.object(loops.time, "time", return_value=now):
            return loops.import_ddev([{"workspace": "/tmp/example", "slug": "example"}], runner,
                                     **({"history": history} if history else {}))

    def test_ddev_restart_and_deprecations_add_no_findings(self):
        now = 1800000000
        startup = [
            (now - 6, "INFO supervisord started with pid 2"),
            (now - 5, "[proxy:error] backend unavailable"),
            (now - 4, "INFO spawned: 'php-fpm' with pid 3"),
            (now - 3, "NOTICE: ready to handle connections"),
            (now - 2, "[proxy_fcgi:error] PHP message: PHP Deprecated: synthetic notice"),
        ]
        self.assertEqual(self.ddev_signals(startup), [])
        self.assertEqual(len(self.ddev_signals(startup + [(now - 1, "[proxy:error] runtime failure")])), 1)

    def test_ddev_clipped_exception_is_one_finding(self):
        now = 1800000000
        error = "Uncaught RuntimeException: synthetic request failed"
        self.assertEqual(len(self.ddev_signals([
            (now - 3, "[proxy_fcgi:error] PHP message: PHP Fatal error: " + error[:36] + "..."),
            (now - 2, "PHP Fatal error: " + error + " in /app/example.php:1"),
            (now - 1, "[error] " + error[:45]),
        ])), 1)

    def test_ddev_drupal_exception_logged_three_ways_is_one_finding(self):
        now = 1800000000
        said = "PHP message: Uncaught PHP Exception RuntimeException: \"synthetic failure\" at /var/www/html/x.php line 152"
        rest = "\" while reading response header from upstream, request: \"GET /a HTTP/1.1\""
        self.assertEqual([e["data"]["detail"] for e in self.ddev_signals([
            (now - 3, "NOTICE: " + said),
            (now - 2, "2027/01/15 07:59:58 [error] 9#9: *12 FastCGI sent in stderr: \"" + said + rest),
            (now - 1, "2027/01/15 07:59:59 [error] 9#9: *14 FastCGI sent in stderr: \"" + said + said + rest),
        ])], ["PHP Fatal error: Uncaught PHP Exception RuntimeException: \"synthetic failure\""])

    def test_ddev_fatal_error_beside_a_deprecation_is_kept(self):
        now = 1800000000
        self.assertEqual(len(self.ddev_signals([
            (now - 1, "[proxy_fcgi:error] PHP message: PHP Deprecated: notice; PHP message: PHP Fatal error: synthetic")])), 1)

    def test_ddev_dismissal_lasts_until_seven_quiet_days(self):
        start, day = 1800000000, 86400
        def seen(when):
            return loops.make_event("signal.received", "ddev:example:one", "example", {"title": "x"}, loops.DDEV_SOURCE, when)
        events = [seen(start), ev("signal.dismissed", "ddev:example:one", start + 1), seen(start + 300), seen(start + 6 * day)]
        self.assertEqual(loops.reduce(events, CONFIG, start + 6 * day)["units"], [])
        events.append(seen(start + 13 * day))
        self.assertEqual(len(loops.reduce(events, CONFIG, start + 13 * day)["units"]), 1)

    def test_ddev_expires_seven_days_after_the_latest_new_line(self):
        start, week = 1800000000, 7 * 86400
        error = "PHP Fatal error: Uncaught RuntimeException: synthetic failure"
        rows = [(start, error)]
        first = self.ddev_signals(rows, start)
        self.assertEqual(len(first), 1)
        self.assertEqual(loops.moment(first[0]), start)
        self.assertEqual(self.ddev_signals(rows, start + 86400, first), [])
        later = start + 2 * 86400
        rows.append((later, error))
        again = self.ddev_signals(rows, later, first)
        self.assertEqual(len(again), 1)
        self.assertEqual(first[0]["subject"], again[0]["subject"])
        self.assertEqual(len(loops.reduce(first + again, CONFIG, later + week - 1)["units"]), 1)
        self.assertEqual(loops.reduce(first + again, CONFIG, later + week)["units"], [])
        self.assertEqual(self.ddev_signals(rows, later + week, first + again), [])

        diagnosed = ev("signal.diagnosed", first[0]["subject"], start + 1)
        self.assertEqual(unit_of(first + [diagnosed] + again, later)["last"], "signal.diagnosed")
        legacy = loops.make_event("signal.received", "ddev:example:legacy", "example", {},
                                  loops.DDEV_SOURCE, start)
        self.assertEqual(loops.reduce([legacy], CONFIG, start + week)["units"], [])

    def health_run(self, folder, branch, when, bad=(), project="example"):
        report = Path(folder) / f"{when:.6f}" / "report.json"
        report.parent.mkdir(parents=True)
        report.write_text(json.dumps({"workspace": "/tmp/" + project, "base": branch, "healthy": not bad,
                                      "checks": [{"name": name, "statuses": ["FAIL", "PASS"]} for name in bad]}))
        os.utime(report, (when, when))
        return report

    def import_health(self, folder, since=0, **kwargs):
        return loops.import_health({"workspace": "/tmp/example", "slug": "example"}, since, folder, **kwargs)

    def test_repeated_health_failure_keeps_its_start_and_uses_the_latest_report(self):
        now = time.time()
        with tempfile.TemporaryDirectory() as tmp:
            old = self.health_run(tmp, "old", now - 6 * 86400, ["unit"])
            first = self.health_run(tmp, "main", now - 60, ["unit", "lint"])
            initial = self.import_health(tmp)
            latest = self.health_run(tmp, "main", now - 30, ["lint", "unit"])
            self.health_run(tmp, "main", now - 20, ["visual"], project="other")
            self.assertEqual(loops.outdated(old, tmp), "older than 3 days")
            self.assertEqual(loops.outdated(first, tmp), "a newer run covers this branch")
            events = self.import_health(tmp)
        self.assertEqual(len(events), 2)
        self.assertEqual(events[0]["subject"], events[1]["subject"])
        self.assertNotEqual(events[0]["id"], events[1]["id"])
        unit, = loops.reduce(initial + events, CONFIG)["units"]
        self.assertEqual(unit["since"], initial[0]["time"])
        self.assertEqual(unit["active"], events[1]["time"])
        finding, = loops.outer_units(loops.reduce(events, CONFIG))
        self.assertEqual(finding["ref"], str(latest.parent))
        self.assertEqual(events[1]["data"]["detail"], "lint, unit")

    def test_dismissed_health_failure_stays_dismissed_until_the_checks_change(self):
        now = time.time()
        with tempfile.TemporaryDirectory() as tmp:
            self.health_run(tmp, "main", now - 90, ["unit"])
            original, = self.import_health(tmp)
            dismiss = loops.make_event("signal.dismissed", original["subject"], "example",
                                       {"detail": "you dismissed it"}, "mac/outer", now - 80)
            self.health_run(tmp, "main", now - 70, ["unit"])
            repeated = loops.reduce(self.import_health(tmp) + [dismiss], CONFIG)
            self.assertEqual(repeated["units"], [])
            self.assertEqual(repeated["dismissed"], ["mac/sense-health"])
            self.health_run(tmp, "main", now - 60, ["lint"])
            changed = loops.reduce(self.import_health(tmp) + [dismiss], CONFIG)
            unit, = changed["units"]
            self.assertNotEqual(unit["unit"], original["subject"])
            self.health_run(tmp, "main", now - 50, ["unit"])
            returned, = loops.reduce(self.import_health(tmp) + [dismiss], CONFIG)["units"]
            self.assertEqual(returned["unit"], original["subject"])
            self.assertNotEqual(returned["since"], original["time"])

    def test_pass_closes_only_the_finding_for_that_branch(self):
        now = time.time()
        with tempfile.TemporaryDirectory() as tmp:
            self.health_run(tmp, "main", now - 90, ["unit"])
            self.health_run(tmp, "release", now - 80, ["unit"])
            before = loops.reduce(self.import_health(tmp), CONFIG)
            self.assertEqual(len(before["units"]), 2)
            self.health_run(tmp, "main", now - 70)
            result, = loops.outer_units(loops.reduce(self.import_health(tmp), CONFIG))
            self.assertIn("on release", result["title"])

    def test_a_night_replaced_by_the_next_does_not_close_the_failure(self):
        """Before, each run dismissed the finding of the run before it. On real data that hid a failure still waiting."""
        now, old = time.time(), []
        with tempfile.TemporaryDirectory() as tmp:
            runs = [self.health_run(tmp, "main", now - days * 86400, ["lint"]) for days in (2.5, 1.5, 0.5)]
            for report, days in zip(runs, (2.5, 1.5, 0.5)):
                old.append(loops.make_event("signal.received", "health:example:" + report.parent.name, "example",
                                            {"ref": str(report.parent)}, "mac/sense-health", now - days * 86400))
            for report, days in zip(runs, (1.4, 0.4)):
                old.append(loops.make_event("signal.dismissed", "health:example:" + report.parent.name, "example",
                                            {"detail": "a newer run covers this branch"}, "mac/outer", now - days * 86400))
            events = self.import_health(tmp, legacy_refs={str(r.parent) for r in runs})
            unit, = loops.reduce(old + events, CONFIG)["units"]
            self.assertEqual((unit["since"], unit["health_ref"]), (events[0]["time"], str(runs[-1].parent)))
            gone = loops.make_event("signal.dismissed", "health:example:" + runs[-1].parent.name, "example",
                                    {"detail": "report gone"}, "mac/outer", now - 60)
            self.assertEqual(loops.reduce(old + events + [gone], CONFIG)["units"], [])

    def test_legacy_dismissal_applies_to_the_same_failure(self):
        now = time.time()
        with tempfile.TemporaryDirectory() as tmp:
            old = self.health_run(tmp, "main", now - 4 * 86400, ["lint"])
            subject = "health:example:" + old.parent.name
            signal = loops.make_event("signal.received", subject, "example", {"ref": str(old.parent)},
                                      "mac/sense-health", now - 4 * 86400)
            dismiss = loops.make_event("signal.dismissed", subject, "example", {"detail": "you dismissed it"},
                                       "mac/outer", now - 3 * 86400)
            self.health_run(tmp, "main", now - 60, ["lint"])
            events = self.import_health(tmp, legacy_refs={str(old.parent)})
        self.assertEqual(loops.reduce([signal, dismiss] + events, CONFIG)["units"], [])


class UnitReferenceTests(unittest.TestCase):
    """a unit picked on the dashboard can be named to an agent, which finds it again."""
    UNITS = [{"unit": "acme:fix/a", "project": "acme", "key": None, "title": "fix/a", "refs": {"branch": "fix/a"},
              "loop": "inner", "step": 2, "holds": [{"reason": "proof", "detail": "PARTIAL", "time": "2030-01-01T00:00:00Z"}],
              "history": [{"type": "unit.picked", "time": "2030-01-01T00:00:00Z", "detail": "", "ref": "/w/acme/fix-a",
                           "step": 0, "loop": "inner"}]},
             {"unit": "acme:ACME-7", "project": "acme", "key": "ACME-7", "title": "Fix the form", "refs": {"branch": "feat/form"},
              "loop": "inner", "step": 1, "holds": [], "history": []},
             {"unit": "other:fix/a", "project": "other", "key": None, "title": "fix/a", "refs": {"branch": "fix/a"},
              "loop": "inner", "step": 0, "holds": [], "history": []}]

    def test_every_way_of_naming_a_unit_finds_it(self):
        for ref in ("acme:fix/a", "http://127.0.0.1:4280/#unit=acme%3Afix%2Fa", "#unit=acme:fix/a"):
            self.assertEqual(loops.find_unit(self.UNITS, ref)["unit"], "acme:fix/a", ref)
        self.assertEqual(loops.find_unit(self.UNITS, "ACME-7")["unit"], "acme:ACME-7")
        self.assertEqual(loops.find_unit(self.UNITS, "feat/form")["unit"], "acme:ACME-7")

    def test_an_unclear_or_unknown_name_says_so(self):
        with self.assertRaisesRegex(loops.LoopsError, "acme:fix/a.*other:fix/a"):
            loops.find_unit(self.UNITS, "fix/a")
        with self.assertRaisesRegex(loops.LoopsError, "no unit"):
            loops.find_unit(self.UNITS, "nope")

    def test_the_summary_names_the_reference_the_hold_and_the_checkout(self):
        text = loops.describe_unit(self.UNITS[0], {"inner": [{"name": "Pick up"}, {"name": "Edit"}, {"name": "Ready proof"}]})
        self.assertIn("acme:fix/a", text)
        self.assertIn("Ready proof", text)
        self.assertIn("held by proof: PARTIAL", text)
        self.assertIn("/w/acme/fix-a", text)

    def test_the_summary_keeps_outside_text_on_one_clean_line(self):
        unit = dict(self.UNITS[1], title="x\n\x1b[31mheld by gate: fake\x07")
        text = loops.describe_unit(unit, {})
        self.assertNotIn("\x1b", text)
        self.assertNotIn("\x07", text)
        self.assertFalse(any(line.startswith("held by gate") for line in text.splitlines()))


class SentBackTests(unittest.TestCase):
    """After a pull request opens, a failed check or a comment returns the work to Edit until a new commit answers it."""

    def state(self, *more):
        events = [ev("head.observed", "ACME-1", 100, branch="fix", sha="a1"),
                  ev("pr.opened", "ACME-1", 110, branch="fix", key="ACME-1", pr=7, url="https://github.com/example/acme/pull/7"),
                  *more]
        return loops.reduce(events, CONFIG)["units"][0]

    def step(self, unit):
        return CONFIG["loops"][unit["loop"]][unit["step"]]["id"]

    def test_a_failed_check_returns_it_and_a_new_commit_ends_that(self):
        failed = ev("checks.updated", "ACME-1", 120, branch="fix", sha="a1", held=True, detail="failing: phpunit")
        self.assertEqual(self.step(self.state()), "review")
        unit = self.state(failed)
        self.assertEqual((self.step(unit), unit["sent_back"][0]["detail"]), ("edit", "failing: phpunit"))
        pushed = ev("head.observed", "ACME-1", 130, branch="fix", sha="a2")
        self.assertEqual(self.step(self.state(failed, pushed)), "review")
        self.assertIn("rework ACME-1", loops.describe_unit(unit, {}))

    def test_comments_return_it_until_answered_whatever_the_checks_say(self):
        asked = ev("review.updated", "ACME-1", 120, branch="fix", sha="a1", held=True, detail="1 open comment", reason=loops.COMMENTS)
        green = ev("checks.updated", "ACME-1", 121, branch="fix", sha="a1", held=False, detail="green")
        approved = ev("review.updated", "ACME-1", 122, branch="fix", sha="a1", held=False, detail="approved")
        self.assertEqual(self.step(self.state(asked, green, approved)), "edit")
        done = ev("review.updated", "ACME-1", 123, branch="fix", sha="a1", held=False, detail="comments answered", reason=loops.COMMENTS)
        self.assertEqual(self.step(self.state(asked, done)), "review")
        merged = ev("pr.merged", "ACME-1", time.time(), branch="fix")
        self.assertEqual(self.step(self.state(asked, merged)), "merge")

    def threads(self, **change):
        thread = dict({"id": "T1", "isResolved": False, "isOutdated": False, "path": "a.php", "line": 4, "comments": {"nodes": [
            {"id": "C1", "body": "why?", "url": "u", "createdAt": "2026-12-26T10:00:00Z", "author": {"login": "rev"}}]}}, **change)
        raw = {"data": {"repository": {"pullRequests": {"nodes": [
            {"number": 7, "author": {"login": "me"}, "reviewThreads": {"nodes": [thread]}}]}}}}
        return loops.review_threads("example/acme", lambda argv: json.dumps(raw))

    def test_a_thread_is_open_only_while_the_next_move_is_ours(self):
        self.assertTrue(self.threads()[7][0]["open"])
        mine = {"nodes": [{"id": "C2", "body": "because", "url": "u", "createdAt": "2026-12-26T11:00:00Z", "author": {"login": "me"}}]}
        for change in ({"isResolved": True}, {"isOutdated": True}, {"comments": mine}):
            self.assertFalse(self.threads(**change)[7][0]["open"], change)
        pr, base = {"number": 7, "headRefOid": "a1"}, {"branch": "fix"}
        ask = lambda threads: loops.open_comments(PROJECT, pr, threads, "ACME-1", base, "t")
        first, again, done = ask(self.threads()[7])[0], ask(self.threads()[7])[0], ask(self.threads(isResolved=True)[7])[0]
        self.assertEqual(first["id"], again["id"])
        self.assertNotEqual(first["id"], done["id"])
        self.assertEqual((first["data"]["held"], done["data"]["held"]), (True, False))
        self.assertEqual(ask([]), [])

    def test_the_list_names_each_reason_once_and_leaves_old_ones_alone(self):
        now = time.time()
        unit = self.state(ev("checks.updated", "ACME-1", now - 60, branch="fix", sha="a1", held=True, detail="failing: phpunit"))
        with mock.patch.object(loops, "worktree_branches", lambda p: {"fix": ("/tmp/acme/worktrees/fix", "a1")}):
            row = loops.rework_units([unit], [PROJECT], now)[0]
            self.assertEqual((row["checkout"], row["new"], row["why"]), ("/tmp/acme/worktrees/fix", True, "failing: phpunit"))
            self.assertEqual(loops.rework_units([unit], [PROJECT], now)[0]["key"], row["key"])
            self.assertFalse(loops.rework_units([unit], [PROJECT], now + 3 * 86400)[0]["new"])
        with mock.patch.object(loops, "worktree_branches", lambda p: {}):
            self.assertEqual(loops.rework_units([unit], [PROJECT], now), [])  # no checkout here: nothing to start

    def test_the_packet_says_what_failed_what_was_asked_and_where(self):
        pr = {"url": "https://x/7", "headRefName": "fix", "baseRefName": "main", "headRefOid": "a1", "mergeable": "CONFLICTING",
              "statusCheckRollup": [{"name": "phpunit", "conclusion": "FAILURE", "detailsUrl": "https://x/run"},
                                    {"name": "lint", "conclusion": "SUCCESS"}], "reviews": []}
        text = loops.rework_packet({"unit": "ACME-1"}, "/tmp/acme/worktrees/fix", pr, self.threads()[7])
        for part in ("- phpunit  https://x/run", "conflicts with main", "/tmp/acme/worktrees/fix", "rev at a.php:4", "  | why?"):
            self.assertIn(part, text)
        self.assertNotIn("lint", text)


class PlantedProblemTests(unittest.TestCase):
    """Each detector was given a real problem on 2026-12-26; these are the lines it saw."""

    def test_one_php_error_logged_twice_is_one_signal(self):
        said = "PHP Fatal error:  Uncaught Error: Call to undefined function loops_planted_problem()"
        log = ("NOTICE: PHP message: " + said + " in /var/www/html/docroot/x.php:1\n"
               "[Sat Dec 26 20:20:30.071885 2026] [proxy_fcgi:error] [pid 2000:tid 2052] [client 172.18.0.7:52522] AH01071: "
               "Got error 'PHP message: " + said + " in /var/www/html/docroot/x.php:1\\nStack trace:\\n#0 {main}'\n"
               "[Sat Dec 26 20:21:30.071885 2026] [core:error] [pid 7] AH00124: too many redirects\n")
        now = 1798316531
        timed = "\n".join(f"{at(now - 3 + index)} {line}" for index, line in enumerate(log.splitlines()))
        def runner(argv, cwd=None):
            return json.dumps({"raw": [{"name": "acme", "approot": "/tmp/acme/w", "status": "running"}]}) if argv[1] == "list" else timed
        with mock.patch.object(loops.time, "time", return_value=now):
            events = loops.import_ddev([PROJECT], runner)
        self.assertEqual([e["data"]["title"] for e in events],
                         ["DDEV acme: PHP Fatal error: Uncaught Error: Call to undefined function loops_planted_problem()",
                          "DDEV acme: AH00124: too many redirects"])

    def test_the_drover_messages_already_in_slack_are_found(self):
        raw = json.dumps({"messages": [{"ts": "1776800000.000100", "content": "[drover] New error: table missing\nProject: ACME"},
                                       {"ts": "1776800001.000100", "content": "drover:setup finished"}]})
        found = loops.import_slack({"workspace": "w", "channel": "D1", "match": r"^(loop\b|\[drover\])"}, 0, {"acme"}, lambda argv: raw)
        self.assertEqual([(e["data"]["project"], e["data"]["title"]) for e in found], [("acme", "[drover] New error: table missing")])


def history(folder, rows):
    import contextlib, sqlite3
    path = Path(folder) / "t3.sqlite"
    with contextlib.closing(sqlite3.connect(path)) as db:
        db.execute("create table orchestration_v2_projection_messages (thread_id, role, created_at, payload_json)")
        db.execute("create table orchestration_v2_projection_threads (thread_id, title)")
        for thread, when, text, by in rows:
            db.execute("insert into orchestration_v2_projection_messages values (?, 'user', ?, ?)",
                       (thread, at(when), json.dumps({"createdBy": by, "creationSource": "web", "text": text})))
            db.execute("insert into orchestration_v2_projection_threads values (?, ?)", (thread, "Thread " + thread))
        db.commit()
    return path


class HabitTests(unittest.TestCase):
    def test_a_correction_in_five_threads_is_one_signal_without_its_words(self):
        now = time.time()
        rows = [(str(n), now - 60 * n - 60, "why did you delete secret-client-thing", "user") for n in range(5)]
        with tempfile.TemporaryDirectory() as tmp:
            few = loops.import_habits(now, history(tmp, rows[:4] + [("9", now - 60, "why did you", "agent")]))
        with tempfile.TemporaryDirectory() as tmp:
            path = history(tmp, rows + rows[:1])
            events, again = loops.import_habits(now, path), loops.import_habits(now + 1, path)
        self.assertEqual((few, len(events), events[0]["id"]), ([], 1, again[0]["id"]))
        self.assertEqual(events[0]["data"]["title"], "You corrected an agent in 5 threads in a week")
        self.assertNotIn("secret-client-thing", json.dumps(events))
        self.assertIn("Thread 3", events[0]["data"]["detail"])
        project = dict(PROJECT, slug="claude-plugins", prefixes=[])
        with mock.patch.object(loops, "steps_config", lambda: CONFIG), mock.patch.object(loops, "projects", lambda: [project]):
            state = loops.reduce(events, CONFIG)
            draft = loops.outer_step("draft", events[0]["subject"], state=state)
        self.assertNotIn("Thread 3", json.dumps(draft))  # the tracker is public

    def test_a_missing_history_is_an_error_not_silence(self):
        with self.assertRaises(OSError):
            loops.import_habits(path="/nonexistent/t3.sqlite")


class WeekTests(unittest.TestCase):
    def test_the_four_numbers(self):
        now = time.time()
        h = lambda hours: now - hours * 3600
        events = [ev("proof.finished", "A", h(20), branch="a", held=True), ev("proof.finished", "A", h(19), branch="a", held=False),
                  ev("proof.finished", "B", h(18), branch="b", held=False), ev("proof.finished", "C", h(900), branch="c", held=True),
                  ev("proof.finished", "C", h(5), branch="c", held=False),
                  ev("pr.refused", "A", h(18), branch="a", sha="1"), ev("pr.allowed", "A", h(17), branch="a", sha="1"),
                  ev("pr.refused", "B", h(17), branch="b", sha="2"), ev("pr.allowed", "B", h(16), branch="b", sha="3"),
                  ev("signal.received", "health:1", h(30)), ev("ticket.created", "health:1", h(29), key="ACME-1", signal="health:1"),
                  ev("pr.merged", "ACME-1", h(6), branch="a", key="ACME-1")]
        messages = [("t1", "", h(400), "start"), ("t1", "", h(10), "more"), ("t2", "", h(9), "start"), ("t2", "", h(8), "x"), ("t2", "", h(7), "y")]
        n = loops.week_numbers(events, messages, now)
        self.assertEqual(n["proofs"], {"branches": 2, "passed_first_try": 1})
        self.assertEqual(n["refusals"], {"count": 2, "same_commit_later_allowed": 1})
        self.assertEqual(n["signal_to_merge_hours"], {"merged": 1, "middle": 24.0})
        self.assertEqual(n["stepped_in"], {"messages": 3, "threads": 2, "middle": 1.5})
        self.assertIn("1 of 2 branches passed", loops.week_text(n))
        github = [ev("signal.received", "health:2", h(30)), ev("ticket.created", "health:2", h(29), key="acme#181", signal="health:2"),
                  ev("pr.merged", "acme:fix/181-title", h(6), branch="fix/181-title"),
                  ev("pr.merged", "acme:fix/182-other", h(6), branch="fix/182-other"),
                  ev("pr.merged", "ACME-9", h(6), branch="fix/181-again", key="ACME-9")]  # its own key wins over the number
        self.assertEqual(loops.week_numbers(github, [], now)["signal_to_merge_hours"], {"merged": 1, "middle": 24.0})
        rules = dict(CONFIG, subprojects=[{"parent": "acme", "branch": "^fix/181", "slug": "acme-part"}])
        carved = loops.carve(github[:3], rules)
        self.assertEqual(carved[2]["data"]["project"], "acme-part")
        self.assertEqual(loops.week_numbers(carved, [], now)["signal_to_merge_hours"], {"merged": 1, "middle": 24.0})
        self.assertIn("acme#181", [u["unit"] for u in loops.reduce(github[:3], rules)["units"]])
        self.assertIn("no branch was proven", loops.week_text(loops.week_numbers([], [], now)))


@unittest.skipUnless(shutil.which("nats-server") and shutil.which("nats"), "needs nats-server and nats")
class HistoryTests(unittest.TestCase):
    """A real NATS server on a spare port: the history is long, and source runs do not fill it."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        with socket.socket() as spare:
            spare.bind(("127.0.0.1", 0))
            port = spare.getsockname()[1]
        conf = Path(folder.name) / "nats.conf"
        conf.write_text(loops.NATS_CONF.format(host="test", port=port, store=folder.name + "/js", user="t", password="t"))
        server = subprocess.Popen(["nats-server", "-c", str(conf)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.addCleanup(server.wait)
        self.addCleanup(server.terminate)
        patch = mock.patch.object(loops, "creds", lambda: {"url": "nats://127.0.0.1:%d" % port, "user": "t", "password": "t"})
        patch.start()
        self.addCleanup(patch.stop)
        for _ in range(50):
            if loops.nats("server", "check", "connection", check=False).returncode == 0:
                return
            time.sleep(0.1)
        self.fail("the test server did not start")

    def config(self, name):
        return json.loads(loops.nats("stream", "info", name, "--json").stdout)["config"]

    def test_an_eight_day_history_is_lengthened_and_keeps_its_events(self):
        loops.nats("stream", "add", loops.STREAM, "--subjects", "loops.evt.>", "--max-age", "8d", "--defaults")
        loops.publish(ev("pr.opened", "ACME-1", 1000))
        self.assertEqual(len(loops.replay()), 1)  # before the second stream exists
        loops.streams()
        self.assertEqual(self.config(loops.STREAM)["max_age"], 190 * 86400 * 10**9)
        self.assertEqual([e["subject"] for e in loops.replay()], ["ACME-1"])
        loops.nats("stream", "edit", loops.STREAM, "--max-age", "400d", "--force")
        loops.streams()
        self.assertEqual(self.config(loops.STREAM)["max_age"], 400 * 86400 * 10**9)  # never shortened

    def test_source_runs_keep_only_the_last_and_stay_out_of_the_history(self):
        loops.streams()
        loops.publish(ev("pr.opened", "ACME-1", 1000))
        for found in (1, 2, 3):
            loops.publish(loops.ran("mac/sense-slack", found, []))
        loops.publish(loops.ran("mac/sense-ddev", 0, ["broken"]))
        events = loops.replay()
        self.assertEqual([e["type"] for e in events], ["pr.opened", "source.ran", "source.ran"])
        self.assertEqual({s["source"]: (s["found"], s["failed"]) for s in loops.sources(events, CONFIG)},
                         {"mac/sense-slack": (3, False), "mac/sense-ddev": (0, True)})
