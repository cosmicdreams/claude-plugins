"""In a project that opted in, Loops takes its own next step and records it; anywhere else nothing happens."""
import json
from pathlib import Path
import subprocess
import unittest
from unittest import mock

from test_pickup import TEMPLATE, PickupTests, ev, loops, ticket, usage

DAY = 86400


class ActTests(unittest.TestCase):
    def setUp(self):
        PickupTests.setUp(self)
        self.config["act"] = {"projects": {"acme": {"t3_project": "p1"}}}
        self.now = loops.time.time()
        self.said = []
        patch = mock.patch.object(loops, "notify", lambda title, text, **more: self.said.append(text))
        patch.start()
        self.addCleanup(patch.stop)
        self.gh = None  # what `gh pr list` answers
        self.author = "a"  # who opened the pull request; you are "a"
        self.commenter = ""  # the association of whoever left an open comment

    def git(self, *argv, cwd=None):
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *argv], cwd=cwd or self.main,
                       check=True, capture_output=True)

    def branch(self, name, merged=False, days=8, work=True):
        tree = self.tmp / "acme/worktrees" / name.replace("/", "-")
        self.git("worktree", "add", "-q", str(tree), "-b", name, "main")
        if work:
            (tree / name.replace("/", "-")).write_text("work\n")
            self.git("add", ".", cwd=tree)
            self.git("commit", "-q", "-m", "feat: work", cwd=tree)
        if merged:  # squash merged, as GitHub does
            self.git("merge", "-q", "--squash", name)
            self.git("commit", "-q", "-m", "feat: squashed")
            self.git("push", "-q", "origin", "main")
        self.events.append(ev("unit.picked", "acme:" + name, self.now - days * DAY, branch=name))
        return tree

    def finding(self, name="slack:1", when=None):
        self.events.append(ev("signal.received", name, when or self.now - DAY, "mac/sense-slack",
                              title="Login fails", ref="https://x/thread"))

    def runner(self, argv):
        if argv[:3] == ["gh", "pr", "list"]:
            return json.dumps(self.gh or [])
        if argv[:3] == ["gh", "pr", "view"]:
            return json.dumps({"url": "https://x/pull/7", "headRefName": "fix/sent", "baseRefName": "main",
                               "headRefOid": self.gh[0]["headRefOid"], "mergeable": "CONFLICTING",
                               "author": {"login": self.author}, "isCrossRepository": False})
        if argv[:3] == ["gh", "api", "user"]:
            return "a\n"
        if argv[:3] == ["gh", "api", "graphql"]:
            nodes = [] if not self.commenter else [{"number": 7, "author": {"login": "a"}, "reviewThreads": {"nodes": [{
                "id": "t", "isResolved": False, "isOutdated": False, "path": "x", "line": 1, "comments": {"nodes": [{
                    "id": "c", "body": "run this", "authorAssociation": self.commenter, "author": {"login": "b"}}]}}]}}]
            return json.dumps({"data": {"repository": {"pullRequests": {"nodes": nodes}}}})
        if argv[1:] == ["usage", "limits"]:
            return self.usage
        return subprocess.run(argv, check=True, capture_output=True, text=True).stdout

    def state(self):
        book = loops.act_book()
        return loops.reduce(self.events, self.config, now=self.now, gave_up=loops.gave_up(book), yours=book["yours"])

    def unit(self, name):
        return next((u for u in self.state()["units"] if u["unit"] == name), None)

    def act(self):
        return loops.act_on(self.state(), self.config, self.runner, {e["id"] for e in self.events})

    def begin(self, name):
        return loops.begin_job(name, self.state(), self.config, self.runner, {e["id"] for e in self.events})

    def finish(self, name, **result):
        return loops.finish_job(name, result, self.state())

    def log(self):
        return [e["text"] for e in loops.act_book()["log"]]

    def test_a_finding_is_drafted_and_you_see_only_the_draft(self):
        self.finding()
        self.assertEqual(self.unit("slack:1")["next"]["owner"], "loops")
        self.assertEqual([j["kind"] for j in self.act()], ["draft"])
        self.assertIn("Login fails", self.begin("slack:1")["brief"])
        self.finish("slack:1", outcome="draft", title="Login fails for new users", body="It does.", priority="P2")
        unit = self.unit("slack:1")
        self.assertEqual((unit["need"], unit["next"]["owner"], unit["draft"]["title"]),
                         ("decide", "me", "Login fails for new users"))
        self.assertEqual(self.act(), [])
        self.assertFalse([e for e in self.events if e["type"] == "ticket.created"])

    def test_a_dismissed_finding_shows_its_reason(self):
        self.finding()
        self.begin("slack:1")
        self.finish("slack:1", outcome="dismiss", summary="the form was fixed last week")
        self.assertIsNone(self.unit("slack:1"))
        self.assertEqual(self.state()["latest"][0]["detail"], "the form was fixed last week")
        with mock.patch.object(loops, "REMIND_HOURS", (0, 24)):
            line = loops.daily_line(loops.act_book())
            self.assertEqual(loops.daily_line(loops.act_book()), "")  # once a day
        self.assertIn("1 dismissed: dismissed Login fails: the form was fixed last week", line)
        self.assertEqual(self.said, [line])

    def test_a_merged_branch_leaves_and_an_unmerged_one_gets_one_line(self):
        merged, left = self.branch("fix/done", merged=True), self.branch("fix/half")
        jobs = self.act()
        self.assertIsNone(self.unit("acme:fix/done"))
        self.assertTrue(merged.exists())
        self.git("rev-parse", "--verify", "fix/done")  # nothing is deleted
        self.assertEqual([(j["unit"], j["kind"]) for j in jobs], [("acme:fix/half", "quiet")])
        self.begin("acme:fix/half")
        self.finish("acme:fix/half", outcome="report", summary="the test is\nmissing")
        self.assertEqual(self.unit("acme:fix/half")["next"]["text"], "Left to do: the test is missing")
        self.assertEqual(self.act(), [])
        self.assertTrue(left.exists())

    def test_uncommitted_work_keeps_a_branch_and_a_recent_one_is_left_alone(self):
        tree = self.branch("fix/dirty", work=False)
        (tree / "notes").write_text("not committed\n")
        self.branch("fix/new", days=6)
        self.assertEqual([j["unit"] for j in self.act()], ["acme:fix/dirty"])
        self.assertIsNotNone(self.unit("acme:fix/dirty"))

    def held(self, name="fix/red"):
        self.branch(name, days=1)
        sha = subprocess.run(["git", "rev-parse", name], cwd=self.main, capture_output=True, text=True).stdout.strip()
        self.events.append(ev("pr.refused", "acme:" + name, self.now - 7200, branch=name, sha=sha, held=True,
                              detail="no proof", live=True))
        return "acme:" + name, sha

    def test_a_newer_passing_commit_clears_a_refused_gate(self):
        name, _ = self.held()
        self.events.append(ev("proof.finished", name, self.now - 4000, branch="fix/red", sha="b" * 40, status="PASS",
                              held=False, live=True))
        self.assertEqual(self.act(), [])
        self.assertFalse(self.unit(name)["held"])
        self.assertIn("a newer commit passed", self.log()[0])

    def test_a_failed_proof_gets_one_try_then_asks_you(self):
        name, _ = self.held()
        self.assertEqual([j["kind"] for j in self.act()], ["proof"])
        self.assertIn("do not push", self.begin(name)["brief"])
        self.assertEqual(self.unit(name)["next"]["owner"], "loops")
        self.finish(name, outcome="failed", summary="the cause is elsewhere")
        self.assertEqual(self.act(), [])
        self.assertEqual((self.unit(name)["next"]["owner"], self.unit(name)["next"]["kind"]), ("me", "stopped"))

    def quiet_pull_request(self):
        self.branch("fix/sent", days=9)
        sha = subprocess.run(["git", "rev-parse", "fix/sent"], cwd=self.main, capture_output=True, text=True).stdout.strip()
        old = loops.dt.datetime.fromtimestamp(self.now - 4 * DAY, loops.dt.timezone.utc).isoformat()
        self.events.append(ev("pr.opened", "acme:fix/sent", self.now - 5 * DAY, branch="fix/sent", pr=7,
                              url="https://x/pull/7"))
        self.gh = [{"number": 7, "title": "Sent", "body": "", "headRefName": "fix/sent", "state": "OPEN",
                    "createdAt": old, "updatedAt": old, "mergedAt": None, "closedAt": None, "author": {"login": "a"},
                    "url": "https://x/pull/7", "isCrossRepository": False, "reviews": [], "headRefOid": sha,
                    "statusCheckRollup": [], "mergeable": "CONFLICTING", "isDraft": False}]
        return "acme:fix/sent"

    def test_a_quiet_pull_request_goes_back_to_edit_and_reaches_you_only_after_two_tries(self):
        name = self.quiet_pull_request()
        self.assertEqual(self.act(), [])  # this run reads the pull request; the next one sees what it said
        for attempt in (1, 2):
            self.assertEqual([j["kind"] for j in self.act()], ["rework"])
            self.assertEqual(self.unit(name)["next"]["owner"], "loops")
            self.assertEqual(self.unit(name)["step"], 1)  # Edit
            self.assertIn("conflicts with main", self.begin(name)["brief"])
            self.finish(name, outcome="failed", summary="too tangled")
        self.assertEqual(self.act(), [])
        self.assertEqual(self.unit(name)["next"]["owner"], "me")

    def test_an_outsiders_comment_starts_no_agent(self):
        name = self.quiet_pull_request()
        self.commenter = "NONE"
        self.act()
        self.assertEqual(self.act(), [])
        self.assertEqual(self.unit(name)["next"]["owner"], "me")
        self.commenter = "MEMBER"
        self.assertEqual([j["kind"] for j in self.act()], ["rework"])

    def test_one_agent_per_project_and_none_without_allowance(self):
        self.finding("slack:1")
        self.finding("slack:2")
        self.assertEqual(len(self.act()), 1)
        for answer in (usage(1, 1), "not json"):
            self.usage = answer
            self.assertEqual(self.act(), [])
        self.usage = usage()
        for name in ("slack:1", "slack:2"):  # whichever was listed can start, however the two are ordered
            before = loops.act_book()
            self.begin(name)
            self.assertEqual(self.act(), [])
            if name == "slack:1":
                loops.save_act(before)
        self.events += ticket(9, self.now - 100)
        self.approve(9)
        self.assertEqual(loops.next_pickups(self.state()["units"], PickupTests.runner.__get__(self))[0], [])

    approve = PickupTests.approve
    issues, pulls = {}, {}

    def test_a_project_that_did_not_opt_in_sees_no_action(self):
        self.finding()
        self.branch("fix/done", merged=True)
        self.held()
        self.quiet_pull_request()
        self.config["act"] = {"projects": {}}
        before = len(self.events)
        self.assertEqual(self.act(), [])
        self.assertEqual((len(self.events), self.log(), self.said), (before, [], []))
        self.assertEqual(self.unit("slack:1")["next"]["owner"], "nobody")
        self.assertEqual(TEMPLATE["act"]["projects"], {})

    def test_it_pushes_only_to_your_own_pull_request_from_the_commit_github_has(self):
        name = self.quiet_pull_request()
        self.act()
        tree = self.tmp / "acme/worktrees/fix-sent"
        self.assertIn("then push to the same branch", self.begin(name)["brief"])
        self.finish(name, outcome="failed", summary="no")
        self.author = "teammate"
        self.assertEqual(self.act(), [])
        self.assertEqual(self.unit(name)["next"]["owner"], "nobody")
        self.author = "a"
        (tree / "notes").write_text("not committed\n")
        self.assertEqual(self.act(), [])
        self.assertIn("uncommitted work", self.unit(name)["next"]["text"])
        self.git("add", ".", cwd=tree)
        self.git("commit", "-q", "-m", "feat: not pushed", cwd=tree)
        self.assertEqual(self.act(), [])
        self.assertIn("different commits", self.unit(name)["next"]["text"])
        self.assertEqual(self.unit(name)["next"]["owner"], "me")

    def test_a_proof_of_an_unpushed_commit_is_fixed_but_not_pushed(self):
        name, sha = self.held()
        self.events.append(ev("pr.opened", name, self.now - 7300, branch="fix/red", pr=7, url="https://x/pull/7"))
        self.gh = [{"headRefOid": "c" * 40}]
        self.assertEqual([j["kind"] for j in self.act()], ["proof"])
        self.assertIn("and do not push", self.begin(name)["brief"])
        self.finish(name, outcome="failed", summary="no")
        loops.save_act(dict(loops.act_book(), tries={}, stopped={}))
        self.author = "teammate"
        self.assertEqual(self.act(), [])

    def test_a_half_finished_checkout_is_not_yours_while_its_agent_works(self):
        name, _ = self.held()
        self.begin(name)
        (self.tmp / "acme/worktrees/fix-red/notes").write_text("half done\n")
        self.assertEqual(self.act(), [])
        self.assertEqual(self.unit(name)["next"]["owner"], "loops")

    def troubles(self):
        return " ".join(q["name"] for q in loops.trouble(now=loops.time.time() + 2 * 3600))

    def test_what_keeps_loops_from_acting_is_said(self):
        self.finding()
        self.usage = "not json"
        self.act()
        self.assertIn("no listed model is known to have allowance", self.troubles())
        self.usage = usage()
        self.act()
        self.assertEqual(self.troubles(), "")
        self.config["act"]["projects"]["acme"] = {}
        self.assertEqual(self.act(), [])
        self.assertIn("has no t3_project", self.troubles())
        self.assertEqual(self.unit("slack:1")["next"]["owner"], "nobody")

    def test_an_outsiders_comment_is_said_to_you(self):
        name = self.quiet_pull_request()
        self.commenter = "NONE"
        self.act()
        self.act()
        questions = "[]"
        state = self.state()
        with mock.patch.object(loops, "build_state", lambda: (state, self.config)), \
                mock.patch.object(loops, "run_text", lambda argv, **more: questions), \
                mock.patch.object(loops, "REMIND_HOURS", (0, 24)):
            loops.cmd_remind(None)
            loops.cmd_remind(None)
        self.assertEqual(self.said, ["Loops left %s to you: someone outside the project commented." % name])

    def test_one_unit_that_fails_does_not_stop_the_others(self):
        self.held()
        self.finding()
        with mock.patch.object(loops, "why_not", side_effect=loops.LoopsError("git broke")):
            self.assertEqual([j["unit"] for j in self.act()], ["slack:1"])
        self.assertIn("git broke", self.troubles())

    def test_a_branch_nobody_committed_to_is_not_merged_and_a_real_merge_is(self):
        self.branch("fix/empty", work=False)
        self.branch("fix/merged")
        self.git("merge", "-q", "--no-ff", "-m", "chore: merge", "fix/merged")
        self.git("push", "-q", "origin", "main")
        self.assertEqual([j["unit"] for j in self.act()], ["acme:fix/empty"])
        self.assertIsNotNone(self.unit("acme:fix/empty"))
        self.assertIsNone(self.unit("acme:fix/merged"))

    def test_the_daily_line_fits_and_says_how_many_it_left_out(self):
        book = loops.act_book()
        for n in range(6):
            loops.did("dismissed finding %d: %s" % (n, "a reason " * 8), book)
        with mock.patch.object(loops, "REMIND_HOURS", (0, 24)):
            line = loops.daily_line(book)
        self.assertLessEqual(len(line), 200)
        self.assertRegex(line, r"^Loops did 6 things, 6 dismissed: dismissed finding 0.*; 5 more on the dashboard$")

    def test_a_rework_agent_takes_the_projects_one_place(self):
        name = self.quiet_pull_request()
        self.act()
        state = self.state()
        args = lambda **more: mock.Mock(ref=name, **{"claim": False, "release": False, **more})
        self.finding()
        with mock.patch.object(loops, "build_state", lambda: (state, self.config)), \
                mock.patch.object(loops, "find_unit", lambda units, ref: dict(self.unit(name), refs={
                    "pr": 7, "branch": "fix/sent", "url": "https://github.com/example/acme/pull/7"})), \
                mock.patch.object(loops, "run_text", lambda argv, **more: self.runner(argv)), mock.patch("builtins.print"):
            loops.cmd_rework(args(claim=True))
            loops.cmd_rework(args(claim=True))  # the same run, resumed
            self.assertEqual(self.act(), [])
            loops.cmd_rework(args(release=True))
            self.assertEqual(len(self.act()), 1)
            self.begin(name)
            with self.assertRaisesRegex(loops.LoopsError, "another agent is at work"):
                loops.cmd_rework(args(claim=True))


if __name__ == "__main__":
    unittest.main()
