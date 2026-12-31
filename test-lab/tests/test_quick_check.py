"""Exercise the after-edit quick check hook as a subprocess."""
import hashlib
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile
import unittest

PLUGIN = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PLUGIN / "scripts"))
from verify_change import select  # noqa: E402
sys.path.insert(0, str(Path(__file__).resolve().parent))
import bus_fake  # noqa: E402


def check(name, argv, on, paths=("src/*",), **extra):
    return dict(name=name, kind="command", paths=list(paths), argv=argv, on=on, **extra)


class QuickCheck(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()
        self.workspace = self.home / "site"
        self.tree = self.workspace / "worktrees/fix"
        (self.tree / "src").mkdir(parents=True)
        self.env = dict(os.environ, HOME=str(self.home))
        subprocess.run(["git", "-C", self.tree, "init", "-q", "-b", "fix"], check=True, env=self.env)
        subprocess.run(["git", "-C", self.tree, "remote", "add", "origin", "https://github.com/example/site.git"],
                       check=True, env=self.env)
        self.file = self.tree / "src/a.php"
        self.file.write_text("<?php\n")
        self.policy = self.home / ".config/test-lab/projects.json"
        self.policy.parent.mkdir(parents=True)
        self.profile = self.home / "profile.json"
        hook = json.loads((PLUGIN / "hooks/hooks.json").read_text())["hooks"]["PostToolUse"][0]
        self.matcher = hook["matcher"]
        self.command = shlex.split(hook["hooks"][0]["command"].replace("${CLAUDE_PLUGIN_ROOT}", str(PLUGIN)))

    def enroll(self, checks, sha=None):
        self.profile.write_text(json.dumps({"checks": checks}))
        sha = sha or hashlib.sha256(self.profile.read_bytes()).hexdigest()
        default = dict(reference=str(self.tree), profile=str(self.profile), sha256=sha)
        self.policy.write_text(json.dumps({str(self.workspace): dict(repo="example/site", branches={},
                                                                    default=default)}))

    def invoke(self, file=None, tool="Edit"):
        event = dict(tool_name=tool, cwd=str(self.tree), tool_input=dict(file_path=str(file or self.file)))
        result = subprocess.run(self.command, input=json.dumps(event), capture_output=True, text=True,
                                env=self.env, timeout=40)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout) if result.stdout.strip() else {}

    def test_failing_edit_check_feeds_back_the_edited_file(self):
        self.enroll([check("lint", [sys.executable, "-c", "import sys; print('bad', sys.argv[1]); sys.exit(1)",
                                    "{file}"], ["edit"], hint="run the linter")])
        out = self.invoke()
        self.assertEqual(out["decision"], "block")
        self.assertIn("bad src/a.php", out["reason"])
        self.assertIn("run the linter", out["reason"])

    def test_passing_and_unmatched_checks_are_silent(self):
        self.enroll([check("ok", [sys.executable, "-c", "pass"], ["edit"]),
                     check("ready only", [sys.executable, "-c", "raise SystemExit(1)"], ["ready"]),
                     check("elsewhere", [sys.executable, "-c", "raise SystemExit(1)"], ["edit"], paths=["docs/*"])])
        self.assertEqual(self.invoke(), {})

    def test_results_are_reported_to_the_loops_bus(self):
        log = bus_fake.install(self.home, self.env)
        self.enroll([check("ok", [sys.executable, "-c", "pass"], ["edit"])])
        self.assertEqual(self.invoke(), {})
        self.enroll([check("lint", [sys.executable, "-c", "raise SystemExit(1)"], ["edit"])])
        self.assertEqual(self.invoke()["decision"], "block")
        events = bus_fake.published(log, want=2)
        self.assertEqual([e["data"]["status"] for _, e in events], ["pass", "fail"])
        subject, first = events[0]
        self.assertEqual(subject, "loops.evt.site.quick.checked")
        self.assertEqual((first["subject"], first["data"]["file"], first["data"]["held"]), ("site:fix", "src/a.php", False))
        self.assertTrue(events[1][1]["data"]["held"])
        self.assertEqual(first["data"]["sha"], "")  # no commit yet: the check is history only in Loops
        subprocess.run(["git", "-C", self.tree, "-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-q",
                        "--allow-empty", "-m", "chore: start"], check=True, env=self.env)
        self.invoke()
        head = subprocess.run(["git", "-C", str(self.tree), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
        self.assertEqual(bus_fake.published(log, want=3)[2][1]["data"]["sha"], head)
        self.assertTrue(first["data"]["observed_at"].endswith("Z"))

    def test_not_enrolled_or_unchanged_tool_does_nothing(self):
        self.assertEqual(self.invoke(), {})
        self.enroll([check("fail", [sys.executable, "-c", "raise SystemExit(1)"], ["edit"])])
        outside = self.home / "other.php"
        outside.write_text("")
        self.assertEqual(self.invoke(outside), {})
        self.assertRegex("Write", self.matcher)
        self.assertNotRegex("Bash", self.matcher)

    def test_only_enrolled_repository_checkouts_run_checks(self):
        self.enroll([check("fail", [sys.executable, "-c", "raise SystemExit(1)"], ["edit"])])
        self.assertEqual(self.invoke()["decision"], "block")
        stray = self.workspace / "stray"
        (stray / "src").mkdir(parents=True)
        subprocess.run(["git", "-C", stray, "init", "-q"], check=True, env=self.env)
        subprocess.run(["git", "-C", stray, "remote", "add", "origin", "https://github.com/example/site.git"],
                       check=True, env=self.env)
        (stray / "src/a.php").write_text("")
        self.assertEqual(self.invoke(stray / "src/a.php"), {})
        subprocess.run(["git", "-C", self.tree, "remote", "set-url", "origin", "https://github.com/other/site.git"],
                       check=True, env=self.env)
        self.assertEqual(self.invoke(), {})

    def test_changed_profile_is_reported_not_run(self):
        self.enroll([check("fail", [sys.executable, "-c", "raise SystemExit(1)"], ["edit"])], sha="0" * 64)
        out = self.invoke()
        self.assertNotIn("decision", out)
        self.assertIn("profile changed since review", out["hookSpecificOutput"]["additionalContext"])

    def test_slow_check_is_skipped_within_budget(self):
        self.enroll([check("slow", [sys.executable, "-c", "import time; time.sleep(30)"], ["edit"], timeout=1)])
        out = self.invoke()
        self.assertIn("not run: slow", out["hookSpecificOutput"]["additionalContext"])

    def test_failed_preflight_stops_quietly(self):
        marker = self.home / "ran"
        self.enroll([dict(check("env", [sys.executable, "-c", "raise SystemExit(2)"], ["edit"]), kind="preflight",
                          hint="ddev start"),
                     check("lint", [sys.executable, "-c", f"open({str(marker)!r}, 'w'); raise SystemExit(1)"], ["edit"])])
        out = self.invoke()
        self.assertNotIn("decision", out)
        context = out["hookSpecificOutput"]["additionalContext"]
        self.assertIn("ddev start", context)
        self.assertIn("lint", context)
        self.assertFalse(marker.exists())

    def test_profile_rules(self):
        files = ["src/a.php"]
        both = check("both", ["true"], ["edit", "ready"])
        self.assertEqual([c["name"] for c in select({"checks": [both]}, files, "edit")[0]], ["both"])
        self.assertEqual(select({"checks": [check("e", ["true"], ["edit"])]}, files)[0], [])
        for bad in (check("x", ["true"], ["save"]), check("x", ["true"], []),
                    check("x", ["{file}"], ["edit", "ready"]), check("x", ["{base}"], ["edit"]),
                    dict(check("x", ["true"], ["edit"]), kind="junit", cases=["a"])):
            with self.assertRaises(ValueError):
                select({"checks": [bad]}, files)


if __name__ == "__main__":
    unittest.main()
