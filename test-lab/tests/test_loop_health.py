"""Health mode in the verifier, and the case-by-case comparison in loop_health.py."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

PLUGIN = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PLUGIN / "scripts"))
from loop_health import summarize  # noqa: E402

JUNIT = """<testsuites><testsuite name="s" tests="3">
<testcase classname="A" name="one"/>
<testcase classname="A" name="two">{two}</testcase>
<testcase classname="A" name="new"/>
</testsuite></testsuites>"""


def run_folder(tmp, n, two, status):
    folder = Path(tmp) / f"run{n}"
    folder.mkdir()
    (folder / "0.out").write_text(JUNIT.format(two=two))
    proof = dict(status=status, seconds=1.0, checks=[dict(name="unit", status=status, seconds=1.0)])
    return folder, proof


class Summary(unittest.TestCase):
    def test_flaky_failing_missing_and_new(self):
        config = {"checks": [dict(name="unit", kind="junit", paths=["*"], argv=["x"],
                                  cases=["A/one", "A/two", "A/gone"]),
                             dict(name="lint", kind="command", paths=["*"], argv=["x"], on=["edit"])]}
        with tempfile.TemporaryDirectory() as tmp:
            runs = [run_folder(tmp, 1, "<failure/>", "FAIL"), run_folder(tmp, 2, "", "PASS")]
            checks, draft = summarize(config, runs)
        self.assertEqual([c["name"] for c in checks], ["unit"])
        unit = checks[0]
        self.assertEqual(unit["flaky"], ["A/two"])
        self.assertEqual(unit["failing"], [])
        self.assertEqual(unit["missing"], ["A/gone"])
        self.assertEqual(unit["new"], ["A/new"])
        self.assertEqual(unit["statuses"], ["FAIL", "PASS"])
        self.assertEqual(unit["skipped"], [])
        self.assertEqual(draft["checks"][0]["cases"], ["A/new", "A/one", "A/two"])
        self.assertEqual(config["checks"][0]["cases"], ["A/one", "A/two", "A/gone"])

    def test_cases_skipped_in_every_run_are_reported(self):
        config = {"checks": [dict(name="unit", kind="junit", paths=["*"], argv=["x"],
                                  cases=["A/one", "A/two", "A/new"])]}
        with tempfile.TemporaryDirectory() as tmp:
            runs = [run_folder(tmp, 1, "<skipped/>", "FAIL"), run_folder(tmp, 2, "<skipped/>", "FAIL")]
            checks, _ = summarize(config, runs)
        self.assertEqual(checks[0]["skipped"], ["A/two"])

    def test_consistent_failure_is_not_flaky(self):
        config = {"checks": [dict(name="unit", kind="junit", paths=["*"], argv=["x"],
                                  cases=["A/one", "A/two", "A/new"])]}
        with tempfile.TemporaryDirectory() as tmp:
            runs = [run_folder(tmp, 1, "<failure/>", "FAIL"), run_folder(tmp, 2, "<error/>", "FAIL")]
            checks, draft = summarize(config, runs)
        self.assertEqual(checks[0]["failing"], ["A/two"])
        self.assertEqual(checks[0]["flaky"], [])
        self.assertEqual(draft, config)


class HealthMode(unittest.TestCase):
    def test_all_runs_every_check_and_never_counts_as_delivery(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            tree = home / "repo"
            tree.mkdir()
            env = dict(os.environ, HOME=str(home))
            def git(*args):
                subprocess.run(["git", "-C", tree, *args], check=True, env=env, capture_output=True)
            git("init", "-q", "-b", "main")
            (tree / "a.txt").write_text("a")
            git("add", "."); git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "a")
            profile = home / "profile.json"
            profile.write_text(json.dumps({"checks": [
                dict(name="fails", kind="command", paths=["docs/*"], argv=[sys.executable, "-c", "raise SystemExit(1)"]),
                dict(name="passes", kind="command", paths=["src/*"], argv=[sys.executable, "-c", "pass"])]}))
            runner = [sys.executable, "-I", PLUGIN / "scripts/verify_change.py", "--tree", tree,
                      "--profile", profile, "--base", "main"]
            plain = subprocess.run(runner, capture_output=True, text=True, env=env)
            self.assertIn("no checks selected", plain.stdout)
            result = subprocess.run(runner + ["--all"], capture_output=True, text=True, env=env)
            self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
            proof = json.loads((Path(result.stdout.strip().split(" | ")[-1]) / "proof.json").read_text())
            self.assertEqual([r["name"] for r in proof["checks"]], ["fails", "passes"])
            self.assertTrue(proof["state"]["all"])
            refused = subprocess.run(runner + ["--all", "--verify", "latest", "--delivery"],
                                     capture_output=True, text=True, env=env)
            self.assertEqual(refused.returncode, 2)


if __name__ == "__main__":
    unittest.main()
