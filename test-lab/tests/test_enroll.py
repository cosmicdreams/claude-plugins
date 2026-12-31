"""Opting a workspace in and out, under a temporary home. Nothing is published."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

PLUGIN = Path(__file__).resolve().parents[1]
ENROLL = PLUGIN / "scripts/enroll.py"


class Enroll(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()
        self.env = dict(os.environ, HOME=str(self.home))
        self.workspace = self.home / "site"
        self.main = self.workspace / "worktrees/main"
        self.main.mkdir(parents=True)
        for args in (["init", "-q", "-b", "main"], ["remote", "add", "origin",
                                                     "git@github.com:example/site.git"]):
            subprocess.run(["git", "-C", self.main, *args], check=True)
        self.profile = self.home / "profile.json"
        self.profile.write_text(json.dumps({"checks": [dict(
            name="exact", kind="assert", paths=["*"], expect="right",
            argv=[sys.executable, "-c", "print('right')"])]}))
        self.policy = self.home / ".config/test-lab/projects.json"

    def run_enroll(self, *args, code=0):
        p = subprocess.run([sys.executable, "-I", ENROLL, *args], env=self.env,
                           capture_output=True, text=True, timeout=30)
        self.assertEqual(p.returncode, code, p.stdout + p.stderr)
        return p

    def test_enroll_writes_one_project_default(self):
        self.run_enroll("enroll", "--workspace", self.workspace, "--profile", self.profile,
                        "--bases", "main,release/2027-1")
        project = json.loads(self.policy.read_text())[str(self.workspace)]
        self.assertEqual(project["repo"], "example/site")
        self.assertEqual(project["branches"], {})
        self.assertEqual(project["default"]["reference"], str(self.main))
        self.assertEqual(project["default"]["bases"], ["main", "release/2027-1"])
        self.assertEqual(len(project["default"]["sha256"]), 64)

    def test_a_new_profile_keeps_the_allowed_targets(self):
        args = ("enroll", "--workspace", self.workspace, "--profile", self.profile)
        self.run_enroll(*args, "--bases", "release/next")
        self.assertIn("Allowed targets kept: release/next", self.run_enroll(*args).stdout)
        project = json.loads(self.policy.read_text())[str(self.workspace)]
        self.assertEqual(project["default"]["bases"], ["release/next"])

    def test_reenroll_keeps_branch_entries_and_backs_up(self):
        self.run_enroll("enroll", "--workspace", self.workspace, "--profile", self.profile)
        projects = json.loads(self.policy.read_text())
        projects[str(self.workspace)]["branches"]["fix"] = {"note": "kept"}
        self.policy.write_text(json.dumps(projects))
        self.run_enroll("enroll", "--workspace", self.workspace, "--profile", self.profile)
        project = json.loads(self.policy.read_text())[str(self.workspace)]
        self.assertEqual(project["branches"], {"fix": {"note": "kept"}})
        self.assertTrue(list(self.policy.parent.glob("projects.json.bak-*")))

    def test_refuses_profile_inside_workspace_and_invalid_profile(self):
        inside = self.workspace / "profile.json"
        inside.write_text(self.profile.read_text())
        self.run_enroll("enroll", "--workspace", self.workspace, "--profile", inside, code=2)
        self.profile.write_text(json.dumps({"checks": [{"name": "x"}]}))
        self.run_enroll("enroll", "--workspace", self.workspace, "--profile", self.profile, code=2)
        self.assertFalse(self.policy.exists())

    def test_refuses_non_github_origin(self):
        subprocess.run(["git", "-C", self.main, "remote", "set-url", "origin",
                        "https://example.com/site.git"], check=True)
        self.run_enroll("enroll", "--workspace", self.workspace, "--profile", self.profile, code=2)

    def test_an_old_codex_hook_is_reported_not_called_present(self):
        hooks = self.workspace / ".codex/hooks.json"
        argv = ("enroll", "--workspace", self.workspace, "--profile", self.profile, "--codex")
        self.run_enroll(*argv)
        old = hooks.read_text().replace("(create|merge)", "create")
        hooks.write_text(old)
        self.assertIn("OUT OF DATE", self.run_enroll(*argv).stdout)
        self.assertEqual(hooks.read_text(), old)

    def test_codex_hook_is_written_once_and_never_overwritten(self):
        self.run_enroll("enroll", "--workspace", self.workspace, "--profile", self.profile, "--codex")
        hooks = self.workspace / ".codex/hooks.json"
        self.assertIn("proof_gate.py", hooks.read_text())
        hooks.write_text('{"hooks": {"Stop": []}}')
        out = self.run_enroll("enroll", "--workspace", self.workspace, "--profile", self.profile,
                              "--codex").stdout
        self.assertIn("left alone", out)
        self.assertEqual(hooks.read_text(), '{"hooks": {"Stop": []}}')

    def test_unenroll_and_status(self):
        self.run_enroll("enroll", "--workspace", self.workspace, "--profile", self.profile)
        self.assertIn("every branch", self.run_enroll("status").stdout)
        self.run_enroll("unenroll", "--workspace", self.workspace)
        self.assertEqual(json.loads(self.policy.read_text()), {})
        self.run_enroll("unenroll", "--workspace", self.workspace, code=2)


if __name__ == "__main__":
    unittest.main()
