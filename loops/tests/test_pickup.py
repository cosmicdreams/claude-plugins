"""A prioritized ticket gets started, an open question gets said, and a ticket filed around Loops gets refused."""
import datetime as dt
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import loops  # noqa: E402
import ticket_gate  # noqa: E402

TEMPLATE = json.loads((Path(loops.PLUGIN) / "templates/loops.json").read_text())


def usage(first=42, second=80, age=60):
    at = dt.datetime.fromtimestamp(loops.time.time() - age, dt.timezone.utc).isoformat()
    account = lambda name, left: {"id": "env:" + name, "limits": {"checkedAt": at, "windows": [
        {"kind": "weekly", "remainingPercent": left}, {"kind": "monthly", "remainingPercent": 0}]}}
    return json.dumps({"accounts": [account("one", first), account("two", second), {"id": "env:three", "limits": None}]})


def ev(etype, subject, when, source="test", **data):
    return loops.make_event(etype, subject, "acme", data, source, when)


def ticket(number, when, priority="P2"):
    key = "acme#%d" % number
    return [ev("signal.received", "review:%d" % number, when, title="Finding %d" % number),
            ev("ticket.created", "review:%d" % number, when + 1, key=key, signal="review:%d" % number),
            ev("unit.prioritized", "review:%d" % number, when + 2, key=key, priority=priority)]


def issue(number, **more):
    return dict({"number": number, "title": "Loops: the same failure comes back again", "body": "Fix it.\n\nDone when: it stays gone.",
                 "state": "OPEN", "labels": [{"name": "bug"}], "url": "https://x/%d" % number, "assignees": [],
                 "closedByPullRequestsReferences": []}, **more)


class PickupTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(subprocess.run, ["rm", "-rf", str(self.tmp)])
        self.main = self.tmp / "acme/worktrees/main"
        self.main.mkdir(parents=True)
        origin = self.tmp / "origin.git"
        for argv in (["init", "-q", "--bare", "-b", "main", str(origin)], ["init", "-q", "-b", "main"],
                     ["-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-q", "--allow-empty", "-m", "chore: start"],
                     ["remote", "add", "origin", str(origin)], ["push", "-q", "origin", "main"]):
            subprocess.run(["git", *argv], cwd=self.main, check=True, capture_output=True)
        profile = self.tmp / "profile.json"
        profile.write_text("{}")
        self.policy = self.tmp / "projects.json"
        self.policy.write_text(json.dumps({str(self.tmp / "acme"): {"repo": "example/acme", "branches": {}}}))
        self.config = dict(TEMPLATE, pickup={
            "left": 10, "models": [{"instance": "one", "model": "m1", "options": {"effort": "medium"}},
                                   {"instance": "two", "model": "m2"}],
            "projects": {"acme": {"t3_project": "p1", "base": "main", "profile": str(profile), "proof": "prove it",
                                  "sha256": hashlib.sha256(b"{}").hexdigest()}}})
        self.issues, self.pulls, self.usage, self.events = {}, {}, usage(), []
        for name, value in (("STATE", self.tmp), ("steps_config", lambda: self.config), ("publish", self.events.append), ("TESTLAB_PROJECTS", self.policy),
                            ("WORKSHOP", self.tmp / "none.json")):
            patch = mock.patch.object(loops, name, value)
            patch.start()
            self.addCleanup(patch.stop)
        for number, priority in ((1, "P2"), (2, "P2"), (3, "P2"), (4, "P1")):
            self.approve(number, priority)

    def runner(self, argv):
        if argv[:3] == ["gh", "pr", "list"]:
            return json.dumps([{"state": n.strip("*"), "isCrossRepository": n[0] == "*"} for n in self.pulls.get(argv[argv.index("--head") + 1], [])])
        if argv[0] == "gh" and self.issues.get(argv[3]) == "gone":
            raise subprocess.CalledProcessError(1, argv)
        if argv[0] == "gh":
            return json.dumps(self.issues.get(argv[3]) or issue(int(argv[3])))
        return self.usage if argv[1:] == ["usage", "limits"] else subprocess.run(argv, check=True, capture_output=True, text=True).stdout

    def approve(self, number, priority="P2", **more):
        said = issue(number, **more)
        loops.approve_ticket("acme#%d" % number, said["title"], said["body"], priority)

    def units(self):
        return loops.reduce(self.events, self.config)["units"]

    def next(self):
        return [n["unit"] for n in loops.next_pickups(self.units(), self.runner)[0]]

    def test_the_most_urgent_then_the_oldest_goes_first_and_low_priorities_wait_for_a_person(self):
        self.approve(1, "P3")
        self.events += ticket(3, 300) + ticket(2, 200) + ticket(1, 100, "P3")
        self.assertEqual(self.next(), ["acme#2"])
        self.events += ticket(4, 400, "P1")
        self.assertEqual(self.next(), ["acme#4"])

    def test_a_started_ticket_reaches_pick_up_and_the_next_waits_until_its_pull_request_is_merged(self):
        self.events += ticket(1, 100) + ticket(2, 200)
        made = loops.start_pickup("acme#1", self.units(), self.runner)
        self.assertEqual(made["branch"], "fix/1-the-same-failure-comes-back")
        self.assertTrue((Path(made["checkout"]) / ".git").exists())
        self.assertIn(made["branch"], json.loads(self.policy.read_text())[str(self.tmp / "acme")]["branches"])
        self.assertIn("  | Done when: it stays gone.", made["brief"])
        self.assertIn("pull_request_create with head %s, base main" % made["branch"], made["brief"])
        unit = next(u for u in self.units() if u["unit"] == "acme#1")
        self.assertEqual((unit["loop"], unit["step"], unit["refs"]["branch"]), ("inner", 0, made["branch"]))
        self.assertEqual(self.next(), [])
        with self.assertRaisesRegex(loops.LoopsError, "another ticket is under way"):
            loops.start_pickup("acme#2", self.units(), self.runner)
        now = loops.time.time()
        self.events.append(ev("pr.opened", "acme:" + made["branch"], now + 1, branch=made["branch"]))
        self.assertEqual(self.next(), [])
        self.events.append(ev("pr.merged", "acme:" + made["branch"], now + 2, branch=made["branch"]))
        self.pulls[made["branch"]] = ["MERGED"]
        self.assertEqual(self.next(), ["acme#2"])

    def test_starting_twice_is_one_pick_up_with_the_same_brief(self):
        self.events += ticket(1, 100)
        first = loops.start_pickup("acme#1", self.units(), self.runner)
        self.assertEqual(loops.start_pickup("acme#1", self.units(), self.runner), first)
        picked = [e["id"] for e in self.events if e["type"] == "unit.picked"]
        seen = loops.import_worktrees({"slug": "acme", "reference": str(self.main), "prefixes": []}, 0)
        self.assertEqual({e["id"] for e in seen if e["type"] == "unit.picked"} | set(picked), {picked[0]})

    def test_a_ticket_someone_else_answers_is_passed_over(self):
        self.events += ticket(1, 100) + ticket(2, 200)
        for more in ({"state": "CLOSED"}, {"labels": [{"name": "blocked"}]}, {"assignees": [{"login": "a"}]},
                     {"closedByPullRequestsReferences": [{"number": 9}]}):
            self.issues["1"] = issue(1, **more)
            self.assertEqual(self.next(), ["acme#2"], more)

    def test_nothing_starts_without_a_known_allowance_or_in_an_unlisted_project(self):
        self.events += ticket(1, 100)
        for said in ("[]", "no", usage(9, 0), usage(age=4 * 3600), usage().replace("env:one", "x").replace("env:two", "y")):
            self.usage = said
            self.assertEqual(self.next(), [], said)
            with self.assertRaisesRegex(loops.LoopsError, "allowance"):
                loops.start_pickup("acme#1", self.units(), self.runner)
        self.usage = usage()
        self.config["pickup"]["projects"] = {}
        self.assertEqual(self.next(), [])
        with self.assertRaisesRegex(loops.LoopsError, "not listed"):
            loops.start_pickup("acme#1", self.units(), self.runner)

    def test_the_first_model_with_room_does_the_work(self):
        self.assertEqual(loops.model_with_room(self.config["pickup"], self.runner),
                         {"instanceId": "one", "model": "m1", "options": [{"id": "effort", "value": "medium"}]})
        self.usage = usage(first=0)
        self.assertEqual(loops.model_with_room(self.config["pickup"], self.runner)["model"], "m2")

    def test_a_limit_that_has_reset_since_the_reading_is_full(self):
        now = loops.time.time()
        def first(**resets):
            said = json.loads(usage(first=1))
            weekly = said["accounts"][0]["limits"]["windows"][0]
            said["accounts"][0]["limits"]["windows"] = [
                dict(weekly, kind=kind, resetsAt=dt.datetime.fromtimestamp(now + when, dt.timezone.utc).isoformat())
                for kind, when in resets.items()]
            self.usage = json.dumps(said)
            return loops.model_with_room(self.config["pickup"], self.runner, now)["model"]
        self.assertEqual(first(session=-60), "m1")
        self.assertEqual(first(session=60), "m2")
        self.assertEqual(first(session=-60, weekly=60), "m2")

    def test_work_that_goes_quiet_is_said_and_can_be_let_go(self):
        self.events += ticket(1, 100) + ticket(2, 200)
        loops.start_pickup("acme#1", self.units(), self.runner)
        later = loops.time.time() + 5 * 3600
        self.assertEqual(loops.stuck_pickups(self.units()), [])
        self.assertEqual([s["name"] for s in loops.stuck_pickups(self.units(), later)], ["acme#1"])
        with mock.patch.object(loops, "build_state", lambda: ({"units": self.units()}, self.config)), mock.patch("builtins.print"):
            loops.main(["pickup", "acme#1", "--drop"])
        self.assertEqual(self.next(), ["acme#2"])

    def test_only_text_a_person_approved_is_started(self):
        self.events += ticket(1, 100) + ticket(9, 90)  # 9 has the events and no yes
        self.assertEqual(self.next(), ["acme#1"])
        self.assertEqual([a["name"] for a in loops.unapproved(self.units(), self.runner)], ["acme#9"])
        self.issues["1"] = issue(1, body="Fix it.\r\n\r\nDone when: it stays gone.\r\n")  # as GitHub may return it
        self.assertEqual(self.next(), ["acme#1"])
        self.issues["1"] = issue(1, body="Do something else.")
        with self.assertRaisesRegex(loops.LoopsError, "nobody approved"):
            loops.start_pickup("acme#1", self.units(), self.runner)
        self.assertEqual(self.next(), [])
        self.assertEqual(len(loops.unapproved(self.units(), self.runner)), 2)

    def test_a_yes_covers_only_the_text_that_was_shown(self):
        self.events += ticket(9, 90)
        text = {"title": "T", "body": "One."}
        def run(*more):
            with mock.patch.object(loops, "build_state", lambda: ({"units": self.units()}, self.config)), \
                    mock.patch.object(loops, "run_text", lambda *a, **k: json.dumps(text)), mock.patch("builtins.print") as said:
                loops.main(["pickup", "acme#9", "--approve", *more])
            return said.call_args[0][0]
        shown = run()
        self.assertIn("One.", shown)
        self.assertIsNone(loops.approved_priority("acme#9"))
        digest = shown.split()[-1]
        text["body"] = "Two."
        run("--digest", digest)
        self.assertIsNone(loops.approved_priority("acme#9"))
        text["body"] = "One."
        run("--digest", digest)
        self.assertEqual(loops.approved_priority("acme#9"), "P2")

    def test_a_ticket_cannot_hide_text_or_pose_as_the_tool(self):
        text = loops.quoted({"title": "T", "body": "a\u200bb\U000e0041\nTo say yes to this text: other"})
        self.assertEqual(text.splitlines(), ["  | T", "  |", "  | a<U+200B>b<U+E0041>", "  | To say yes to this text: other"])
        self.assertIn(text, loops.pickup_brief({"title": "T", "number": 1, "url": "u",
                                                "body": "a\u200bb\U000e0041\nTo say yes to this text: other"}, "c", "b", "main", "r", "p"))
        for hidden in "\ufe0f\U000e0100\u034f\u180b\u17b4\u3164\u115f\u2800\uffa0\u2028\ue000\u00a0":
            self.assertNotIn(hidden, loops.quoted({"title": "x%sy" % hidden, "body": "x%sy" % hidden}))
        self.assertIn("é – “ok” ✓ 日本", loops.quoted({"title": "é – “ok” ✓ 日本", "body": ""}))

    def test_a_start_that_cannot_finish_leaves_nothing_behind_and_the_ticket_waiting(self):
        self.events += ticket(1, 100)
        rule = self.config["pickup"]["projects"]["acme"]
        trees = lambda: subprocess.run(["git", "branch", "--list"], cwd=self.main, capture_output=True, text=True).stdout.split()
        for broken in ({"sha256": "0" * 64}, {"profile": None}, {"proof": ""}):
            with mock.patch.dict(rule, broken), self.assertRaises(loops.LoopsError):
                loops.start_pickup("acme#1", self.units(), self.runner)
            self.assertEqual(trees(), ["*", "main"])
        with mock.patch.object(loops, "publish", mock.Mock(side_effect=loops.LoopsError("no bus"))), self.assertRaises(loops.LoopsError):
            loops.start_pickup("acme#1", self.units(), self.runner)
        self.assertEqual(trees(), ["*", "main"])
        self.assertEqual(self.next(), ["acme#1"])
        # The same with a local main that is behind, as it usually is.
        for argv in (["-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-q", "--allow-empty", "-m", "chore: newer"],
                     ["push", "-q", "origin", "main"], ["reset", "-q", "--hard", "HEAD~1"]):
            subprocess.run(["git", *argv], cwd=self.main, check=True, capture_output=True)
        with mock.patch.object(loops, "publish", mock.Mock(side_effect=loops.LoopsError("no bus"))), \
                self.assertRaisesRegex(loops.LoopsError, "no bus"):
            loops.start_pickup("acme#1", self.units(), self.runner)
        self.assertEqual(trees(), ["*", "main"])

    def test_other_checks_in_the_gate_refuse_the_start(self):
        self.events += ticket(1, 100)
        self.policy.write_text(json.dumps({str(self.tmp / "acme"): {"repo": "example/acme", "default": {"sha256": "1" * 64}}}))
        with self.assertRaisesRegex(loops.LoopsError, "other checks"):
            loops.start_pickup("acme#1", self.units(), self.runner)

    def test_someone_elses_checkout_is_not_taken_over(self):
        self.events += ticket(1, 100)
        branch = loops.branch_for(issue(1))
        subprocess.run(["git", "worktree", "add", "-q", str(self.main.parent / branch.partition("/")[2]), "-b", branch],
                       cwd=self.main, check=True, capture_output=True)
        self.events.append(ev("unit.picked", "acme:" + branch, 150, key="acme#1", branch=branch))
        with self.assertRaisesRegex(loops.LoopsError, "not waiting"):
            loops.start_pickup("acme#1", self.units(), self.runner)

    def test_a_second_branch_does_not_free_the_place_and_a_missed_merge_does(self):
        self.events += ticket(1, 100) + ticket(2, 200)
        made = loops.start_pickup("acme#1", self.units(), self.runner)
        at = loops.time.time()
        self.pulls["fix/1-other"] = ["MERGED"]
        self.events += [ev("unit.picked", "acme#1", at + 1, key="acme#1", branch="fix/1-other"),
                        ev("pr.merged", "acme#1", at + 2, key="acme#1", branch="fix/1-other")]
        self.assertEqual(self.next(), [])
        self.pulls[made["branch"]] = ["OPEN"]
        self.assertEqual(self.next(), [])
        self.pulls[made["branch"]] = ["*CLOSED"]  # from a fork
        self.assertEqual(self.next(), [])
        self.pulls[made["branch"]] = ["MERGED"]  # no pr.merged event ever came
        self.assertEqual(self.next(), ["acme#2"])

    def test_trouble_with_one_ticket_or_project_is_said_and_stops_no_other(self):
        self.events += ticket(1, 100) + ticket(2, 200)
        self.issues["1"] = "gone"
        self.config["pickup"]["projects"] = {"mistyped": {}, **self.config["pickup"]["projects"]}
        ready, wrong = loops.next_pickups(self.units(), self.runner)
        self.assertEqual([r["unit"] for r in ready], ["acme#2"])
        self.assertIn("acme#2 is ready and has not started", wrong.pop())
        self.assertEqual((len(wrong), "mistyped" in wrong[0], "acme#1" in wrong[1]), (2, True, True))
        self.config["pickup"]["models"] = []
        self.assertIn("no model", loops.next_pickups(self.units(), self.runner)[1][1])
        loops.remember_trouble(wrong, 1000)
        loops.remember_trouble(wrong[1:], 2000)
        self.assertEqual(loops.trouble(4000), [])
        self.assertEqual([t["name"] for t in loops.trouble(4700)], wrong[1:])

    def test_a_closed_ticket_asks_for_no_yes_and_a_waiting_one_can_be_let_go(self):
        self.events += ticket(9, 90)
        self.issues["9"] = issue(9, state="CLOSED")
        self.assertEqual(loops.unapproved(self.units(), self.runner), [])
        with mock.patch.object(loops, "build_state", lambda: ({"units": self.units()}, self.config)), mock.patch("builtins.print"):
            loops.main(["pickup", "acme#9", "--drop"])
        self.assertEqual(self.units(), [])

    def test_the_reminder_says_questions_stuck_work_missing_approvals_and_trouble(self):
        self.events += ticket(1, 100) + ticket(9, 90)
        loops.start_pickup("acme#1", self.units(), self.runner)
        loops.remember_trouble(["trouble here"], 1)
        said, noon = [], dt.datetime.now().replace(hour=12) + dt.timedelta(days=1)
        asked = json.dumps([dict(QuestionTests.ASK)])
        with mock.patch.object(loops, "build_state", lambda: ({"units": self.units()}, self.config)), mock.patch("builtins.print"), \
                mock.patch.object(loops, "run_text", lambda argv, **k: asked if "questions" in argv else self.runner(argv)), \
                mock.patch.object(loops.time, "time", lambda: noon.timestamp()), \
                mock.patch.object(loops, "notify", lambda *a, unit="": said.append((*a, unit))):
            loops.cmd_remind(None)
            loops.cmd_remind(None)
        self.assertEqual(said, [("Loops needs you (and 3 more)", "T3 Code, Workflows page: File it?", "a")])
        told = json.loads((self.tmp / "reminded.json").read_text())
        self.assertEqual({k.split("|")[0] for k in told}, {"r1", "stuck", "approve", "trouble"})

    def test_an_event_cannot_raise_the_approved_priority_or_pose_as_a_decision(self):
        self.approve(1, "P3")
        self.events += ticket(1, 100, "P0")
        self.assertEqual(self.next(), [])
        for etype in ("ticket.created", "unit.prioritized"):
            with self.assertRaisesRegex(loops.LoopsError, "records a decision"):
                loops.cmd_emit(mock.Mock(type=etype))

    def test_changed_checks_are_not_used_until_approved_again(self):
        self.events += ticket(1, 100)
        self.config["pickup"]["projects"]["acme"]["sha256"] = "0" * 64
        with self.assertRaisesRegex(loops.LoopsError, "approve them again"):
            loops.start_pickup("acme#1", self.units(), self.runner)
        self.assertFalse([e for e in self.events if e["type"] == "unit.picked"])


class QuestionTests(unittest.TestCase):
    ASK = {"runId": "r1", "name": "ticket a", "kind": "ticket", "request": {"title": "File it?"}}

    def at(self, hour):
        return dt.datetime(2026, 12, 31, hour).timestamp()

    def test_a_question_is_said_at_once_then_every_two_hours_until_it_is_answered(self):
        say, told = loops.remind([self.ASK, dict(self.ASK, runId="r2", kind="someone-elses")], {}, self.at(9))
        self.assertEqual([loops.question_words(q) for q in say], ["File it?"])
        self.assertEqual(loops.remind([self.ASK], told, self.at(10))[0], [])
        self.assertEqual(loops.remind([self.ASK], told, self.at(11))[0], [self.ASK])
        self.assertEqual(loops.remind([], told, self.at(11)), ([], {}))
        self.assertEqual(loops.remind([self.ASK], loops.remind([], told, self.at(10))[1], self.at(10))[0], [])  # one failed look

    def test_nothing_is_said_at_night_and_it_is_said_in_the_morning(self):
        say, told = loops.remind([self.ASK], {}, self.at(3))
        self.assertEqual((say, told), ([], {}))
        self.assertEqual(loops.remind([self.ASK], told, self.at(8))[0], [self.ASK])

    def test_a_title_is_an_argument_and_never_script(self):
        calls = []
        with mock.patch.object(loops, "LOOPS_APP", Path("/nowhere")):
            loops.notify("T", 'x" & do shell script "id', calls.append)
        self.assertEqual(calls[0][-2:], ["T", 'x" & do shell script "id'])

    def test_the_loops_app_sends_it_and_script_editor_only_when_the_app_cannot(self):
        calls = []

        def refused(argv):
            calls.append(argv)
            if argv[0] == __file__:
                raise subprocess.CalledProcessError(3, argv)
        with mock.patch.object(loops, "LOOPS_APP", Path(__file__)):
            loops.notify("T", "words", calls.append, unit="acme#1")
            self.assertEqual(calls, [[__file__, "--notify", "T", "words", "acme#1"]])
            loops.notify("T", "words", refused)
        self.assertEqual([c[0] for c in calls[1:]], [__file__, "/usr/bin/osascript"])


class TicketGateTests(unittest.TestCase):
    def refused(self, command, cwd="/tmp/acme/worktrees/x", tool="Bash", **given):
        listed = {"acme": (Path("/tmp/acme").resolve(), "example/acme", "p1")}
        with mock.patch.object(ticket_gate, "listed", lambda: listed):
            return bool(ticket_gate.refusal({"tool_name": tool, "cwd": cwd, "tool_input": dict(given, command=command)}))

    def test_filing_around_loops_is_refused_however_it_is_written(self):
        for command in ('gh issue create --title "x"', "cd a && gh issue new -t x", 'mk(){ gh issue create -R $R --title "$2"; }',
                        "GH_TOKEN=x /opt/homebrew/bin/gh issue create", "gh issue \\\n create", "echo a\ngh issue create -t x",
                        "gh issue create --body \"$(cat <<'EOF'\nit's here\nEOF\n)\"",
                        'url="$(gh issue create -t x)"', "url=$(gh issue create -t x)", 'url="`gh issue create -t x`"', "url=`gh issue create`",
                        'echo "$(echo "$(gh issue create -t x)")"', "gh -R example/acme issue create", "rtk gh issue create -t x", "rtk bypass gh issue create",
                        "gh --repo example/acme issue create",
                        "# don't forget\ngh issue create -t x", "echo a # it's\ngh issue create"):
            self.assertTrue(self.refused(command), command)
        self.assertTrue(self.refused("", tool="mcp__t3-code__create_issue"))
        self.assertTrue(self.refused("gh issue create -R example/acme", cwd="/tmp/elsewhere"))
        self.assertTrue(self.refused('gh issue create --repo "example/acme"', cwd="/tmp/elsewhere"))

    def test_other_projects_and_mere_mentions_pass(self):
        for command in ("gh issue list", "gh issue create --help", 'git commit -m "docs: say gh issue create is refused"',
                        "grep -rn 'gh issue create' .", "cat > n.md <<'EOF'\ngh issue create\nEOF", "gh issue create -R other/repo"):
            self.assertFalse(self.refused(command), command)
        self.assertFalse(self.refused("gh issue create -t x", cwd="/tmp/other"))
        self.assertFalse(self.refused("gh -R other/repo issue create"))
        self.assertFalse(self.refused("# gh issue create\necho 'it is' \"gh issue create\""))
        self.assertFalse(self.refused("", tool="mcp__linear__create_issue"))
        self.assertFalse(self.refused("", tool="mcp__github__create_issue", owner="other", repo="repo"))
        self.assertTrue(self.refused("", cwd="/tmp/other", tool="mcp__github__create_issue", owner="Example", repo="acme"))

    def test_the_hook_exits_2_with_the_way_through_and_passes_what_it_cannot_read(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            (tmp / "loops.json").write_text(json.dumps({"pickup": {"projects": {"acme": {"t3_project": "p1"}}}}))
            (tmp / "projects.json").write_text(json.dumps({str(tmp / "acme"): {"repo": "example/acme"}}))
            (tmp / "acme").mkdir()
            run = lambda text: subprocess.run([sys.executable, "-I", ticket_gate.__file__], input=text, capture_output=True, text=True,
                                              env={"LOOPS_CONFIG": str(tmp), "TESTLAB_PROJECTS": str(tmp / "projects.json"), "HOME": str(tmp)})
            event = {"tool_name": "Bash", "cwd": str(tmp / "acme"), "tool_input": {"command": "gh issue create -t x"}}
            out = run(json.dumps(event))
            self.assertEqual(out.returncode, 2)
            self.assertIn("--project acme", out.stderr)
            self.assertEqual(run("not json").returncode, 0)
            for project, code in (("p1", 2), ("p2", 0)):
                event = {"tool_name": "mcp__t3-code__create_issue", "cwd": str(tmp), "tool_input": {"projectId": project}}
                self.assertEqual(run(json.dumps(event)).returncode, code)
            for command in ("\n" * 50000 + "ls", '"$(' * 5000):
                self.assertEqual(run(json.dumps({"tool_name": "Bash", "cwd": str(tmp), "tool_input": {"command": command}})).returncode, 0)


if __name__ == "__main__":
    unittest.main()
