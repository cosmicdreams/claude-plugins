"""Exercise the shipped hook as a subprocess, without publishing anything."""
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile
import unittest

PLUGIN = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent))
import bus_fake  # noqa: E402
COMMAND = "gh pr create --repo example/site --base main --head fix --title 'Test change' --draft"


def load_gate():
    spec = importlib.util.spec_from_file_location("proof_gate_for_limits", PLUGIN / "hooks/proof_gate.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Gate(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.home = Path(tmp.name).resolve()
        cls.workspace = cls.home / "site"
        cls.tree = cls.workspace / "worktrees/fix"
        # A stand-in gh goes in bin when a test needs GitHub to answer; the bus service sees the same PATH.
        cls.env = dict(os.environ, HOME=str(cls.home), GH_HOST="github.com",
                       PATH=str(cls.home / "bin") + os.pathsep + os.environ["PATH"])
        cls.policy = cls.home / ".config/test-lab/projects.json"
        cls.policy.parent.mkdir(parents=True)
        cls.profile = cls.home / "profile.json"
        cls.profile.write_text(json.dumps({"checks": [
            dict(name="exact", kind="assert", paths=["*"], expect="right",
                 argv=[sys.executable, "-c", "print('right')"])]}))
        # Fetch only HEAD so source branches like fix/topic cannot collide with fix.
        cls.tree.mkdir(parents=True)
        def git(*args):
            subprocess.run(["git", "-C", cls.tree, *args], check=True, env=cls.env)
        git("init", "-q")
        git("fetch", "-q", "--no-tags", "--depth=2", str(PLUGIN.parent), "HEAD")
        git("checkout", "-q", "-b", "fix", "FETCH_HEAD")
        git("remote", "add", "origin", "https://github.com/example/site.git")
        git("update-ref", "refs/remotes/origin/main", "HEAD^")
        git("update-ref", "refs/remotes/origin/fix", "HEAD")
        output = subprocess.check_output([sys.executable, "-I", PLUGIN / "scripts/verify_change.py",
                                          "--tree", cls.tree, "--profile", cls.profile,
                                          "--base", "refs/remotes/origin/main"], env=cls.env, text=True)
        cls.receipt = Path(output.strip().split(" | ")[-1])
        hook = json.loads((PLUGIN / "hooks/hooks.json").read_text())["hooks"]["PreToolUse"][0]
        cls.matcher = hook["matcher"]
        cls.command = shlex.split(hook["hooks"][0]["command"].replace("${CLAUDE_PLUGIN_ROOT}", str(PLUGIN)))

    def setUp(self):
        self.entry = dict(tree=str(self.tree), base="main", profile=str(self.profile),
                          sha256=hashlib.sha256(self.profile.read_bytes()).hexdigest(),
                          receipt=str(self.receipt))
        self.project = dict(repo="example/site", branches={"fix": self.entry})
        self.save()

    def save(self):
        self.policy.write_text(json.dumps({str(self.workspace): self.project}))

    def invoke(self, code, command=COMMAND, cwd=None, **request):
        tool = "Bash" if command else "mcp__t3_code__pull_request_create"
        self.assertRegex(tool, self.matcher)
        payload = dict(command=command) if command else dict({"base":"main","head":"fix"}, **request)
        event = dict(tool_name=tool, tool_input=payload, cwd=str(cwd or self.tree))
        result = subprocess.run(self.command, input=json.dumps(event), env=self.env,
                                text=True, capture_output=True, timeout=40)
        self.assertEqual(result.returncode, code, result.stderr)
        if code:
            self.assertIn("Blocked (test-lab proof)", result.stderr)

    def test_decisions_are_reported_and_unchanged(self):
        env = dict(self.env)
        log = bus_fake.install(self.home / "bushome", env)
        env["HOME"] = str(self.home / "bushome")
        def run(command):
            event = dict(tool_name="Bash", tool_input=dict(command=command), cwd=str(self.tree))
            return subprocess.run(self.command, input=json.dumps(event), env=dict(env, HOME=str(self.home)),
                                  text=True, capture_output=True, timeout=40).returncode
        # Credentials live in a different home from the policy: point the reporter at them.
        env["LOOPS_CONFIG"] = str(self.home / "bushome/.config/loops")
        self.assertEqual(run("ls"), 0)
        self.assertEqual(run(COMMAND), 0)
        self.assertEqual(run(COMMAND.replace("--base main", "--base other")), 2)
        events = bus_fake.published(log, want=2)
        self.assertEqual([e["type"] for _, e in events], ["pr.allowed", "pr.refused"])
        self.assertEqual(events[0][0], "loops.evt.site.pr.allowed")
        self.assertEqual(events[0][1]["subject"], "site:fix")
        self.assertIn("no reviewed profile", events[1][1]["data"]["detail"])
        head = subprocess.run(["git", "-C", str(self.tree), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
        self.assertEqual((events[0][1]["data"]["sha"], events[0][1]["data"]["live"]), (head, True))
        self.assertNotIn("sha", events[1][1]["data"])  # refused before the checkout was known

    def test_any_unexpected_failure_refuses(self):
        # A gate copied without its helper module must refuse, not exit 1, which Claude treats as allow.
        copy = self.home / "broken-install"
        (copy / "hooks").mkdir(parents=True, exist_ok=True)
        (copy / "scripts").mkdir(exist_ok=True)
        (copy / "hooks/proof_gate.py").write_text((PLUGIN / "hooks/proof_gate.py").read_text())
        (copy / "scripts/verify_change.py").write_text((PLUGIN / "scripts/verify_change.py").read_text())
        (copy / "hooks/loops_emit.py").write_text("raise RuntimeError('broken helper')\n")
        event = dict(tool_name="Bash", tool_input=dict(command=COMMAND), cwd=str(self.tree))
        result = subprocess.run([sys.executable, "-I", copy / "hooks/proof_gate.py"], input=json.dumps(event),
                                env=self.env, text=True, capture_output=True, timeout=40)
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertIn("Blocked (test-lab proof)", result.stderr)

    def refusal(self):
        event = dict(tool_name="Bash", tool_input=dict(command=COMMAND), cwd=str(self.tree))
        result = subprocess.run(self.command, input=json.dumps(event), env=self.env,
                                text=True, capture_output=True, timeout=40)
        self.assertEqual(result.returncode, 2, result.stderr)
        return result.stderr

    def test_an_unpushed_branch_is_named_plainly(self):
        # the refusal used to be git's own error text.
        def ref(*args):
            subprocess.run(["git", "-C", self.tree, "update-ref", *args], check=True, env=self.env)
        ref("-d", "refs/remotes/origin/fix")
        self.addCleanup(ref, "refs/remotes/origin/fix", "HEAD")
        message = self.refusal()
        self.assertIn("fix is not on GitHub yet: push it, then ask again", message)
        self.assertNotIn("rev-parse", message)
        self.assertNotIn("exit status", message)

    def test_a_branch_pushed_before_its_last_commit_is_named_plainly(self):
        def ref(*args):
            subprocess.run(["git", "-C", self.tree, "update-ref", *args], check=True, env=self.env)
        ref("refs/remotes/origin/fix", "HEAD^")
        self.addCleanup(ref, "refs/remotes/origin/fix", "HEAD")
        self.assertIn("GitHub's fix differs from this checkout: push the latest commit", self.refusal())

    def test_current(self):
        self.invoke(0)
        self.invoke(0, None, self.workspace)

    def test_clean_failure_invalidates_old_and_warm_pass(self):
        # The external local fixture simulates a first visit returning a warning.
        profile = self.home / "cold.json"
        fixture = self.home / "rendered.txt"
        check = dict(name="page", kind="assert", paths=["*"], expect="clean",
                     argv=[sys.executable, "-c", "import sys;print(open(sys.argv[1]).read())",
                           str(fixture)])
        profile.write_text(json.dumps(dict(checks=[check])))
        self.entry.update(profile=str(profile), sha256=hashlib.sha256(profile.read_bytes()).hexdigest())

        def run(text, code):
            fixture.write_text(text)
            result = subprocess.run([sys.executable, "-I", PLUGIN / "scripts/verify_change.py",
                                     "--tree", self.tree, "--profile", profile,
                                     "--base", "refs/remotes/origin/main"],
                                    env=self.env, capture_output=True, text=True, timeout=40)
            self.assertEqual(result.returncode, code, result.stdout + result.stderr)
            return result.stdout.strip().split(" | ")[-1]

        self.entry["receipt"] = run("clean", 0)
        self.save()
        self.invoke(0)
        run("warning", 1)
        self.invoke(2)
        self.invoke(2, None)
        for _ in range(2):
            self.entry["receipt"] = run("clean", 0)
            self.save()
            self.invoke(2)
            self.invoke(2, None)

    def use_default(self, **extra):
        # One project-level entry instead of a per-branch entry with a receipt path.
        self.project = dict(repo="example/site", branches={}, default=dict(
            dict(reference=str(self.tree), profile=str(self.profile),
                 sha256=hashlib.sha256(self.profile.read_bytes()).hexdigest()), **extra))
        self.save()

    def test_project_default_finds_the_latest_receipt(self):
        self.use_default()
        self.invoke(0)
        self.invoke(0, None, self.workspace)

    def test_project_default_refuses_stale_work_and_other_branches(self):
        self.use_default()
        dirty = self.tree / "untracked.txt"
        dirty.write_text("unreviewed")
        try:
            self.invoke(2)
            self.invoke(2, None)
        finally:
            dirty.unlink()
        self.invoke(2, None, head="other")
        self.invoke(2, COMMAND.replace("--head fix", "--head other"))

    def test_project_default_limits_targets_and_pins_profile(self):
        self.use_default(bases=["release"])
        self.invoke(2)
        self.use_default()
        self.project["default"]["sha256"] = "0" * 64
        self.save()
        self.invoke(2, None)
        self.use_default(receipt="/tmp/elsewhere")
        self.invoke(2)

    def merge(self, code, command="gh pr merge 7 --repo example/site --squash --match-head-commit SHA", cwd=None, head="fix", base="main",
              sha=None, says=None, **tool):
        """Ask to merge pull request 7, with GitHub answered by a stand-in gh."""
        folder = self.home / "bin"
        folder.mkdir(exist_ok=True)
        now = subprocess.check_output(["git", "-C", self.tree, "rev-parse", "HEAD"], text=True).strip()
        (folder / "gh").write_text("#!/bin/sh\ncat <<'E'\n" + json.dumps(
            dict(headRefName=head, baseRefName=base, headRefOid=sha or now)) + "\nE\n")
        (folder / "gh").chmod(0o755)
        command = command.replace("SHA", now)
        tool = {k: now if v == "SHA" else v for k, v in tool.items()}
        name = "mcp__t3-code__pull_request_merge" if tool else "Bash"
        self.assertRegex(name, self.matcher)
        event = dict(tool_name=name, tool_input=tool or dict(command=command), cwd=str(cwd or self.tree))
        got = subprocess.run(self.command, input=json.dumps(event), text=True, capture_output=True, timeout=40,
                             env=self.env)
        self.assertEqual(got.returncode, code, command + got.stderr)
        if says:
            self.assertIn(says, got.stderr)

    def test_a_retargeted_branch_stays_within_the_allowed_targets(self):
        self.project["default"] = dict(reference=str(self.tree), profile=str(self.profile), sha256=self.entry["sha256"], bases=["next"])
        self.save()
        self.merge(0)  # the target its own entry names
        self.entry["base"] = "next"
        self.save()
        self.merge(2, says="no reviewed profile for this branch and target")

    def test_merging_needs_the_same_proof(self):
        """Two client pull requests merged on 2026-12-18 with no passing proof."""
        self.merge(0)
        self.merge(0, number=7, expectedHeadSha="SHA")
        self.merge(2, sha="0" * 40, says="not the one in fix")
        self.entry["receipt"] = str(self.home / "none")
        self.save()
        self.merge(2, says="no passing proof of this commit")
        self.merge(2, number=7, expectedHeadSha="x")
        self.merge(2, cwd=self.home, says="no passing proof")
        self.merge(2, number=7, repository="example/site", expectedHeadSha="x")

    def test_merges_the_gate_cannot_read_are_refused(self):
        for command in ("gh pr merge", "gh pr merge 7", "gh pr merge 7 --repo example/site --admin",
                        "true && gh pr merge 7 --repo example/site", "gh pr merge $N --repo example/site",
                        "gh api -X PUT repos/example/site/pulls/7/merge",
                        "gh pr -R example/site merge 7", "gh pr --repo=example/site merge 7 --squash",
                        "gh pr 'merge' 7 --repo example/site", "gh pr $'merge' 7 --repo example/site",
                        "gh pr merge 7 --repo example/site --match-head-commit SHA -b {x,--admin}",
                        "gh pr merge 7 --repo example/site --repo other/place",
                        "gh pr merge 7 --repo other/place -t x(N) -Rexample/site", "gh pr merge ^7 --repo example/site",
                        "gh pr merge 7 --repo other/place -Rexample/site", "gh pr merge =7 (a) --repo example/site",
                        "gh pr merge 7 --repo other/place -t \\' {x,--repo=example/site} \\'",
                        "gh pr merge 7 --repo example/site --squash #--match-head-commit SHA",
                        "gh api graphql -f query='mutation{mergePullRequest(input:{pullRequestId:1}){clientMutationId}}'",
                        "gh pr merge https://github.com/example/site/pull/7 --repo other/place",
                        "gh pr merge fix --repo example/site", "cd " + str(self.tree) + " && gh pr merge 7"):
            for cwd in (self.tree, self.home):  # another folder is no way around it
                self.merge(2, command, cwd=cwd)
        self.merge(2, number=7, stack=True, expectedHeadSha="x")
        self.merge(2, number=7, repository="https://github.com/example/site/pull/7", expectedHeadSha="x", cwd=self.home)

    def test_a_merge_is_tied_to_the_proven_commit(self):
        plain = "gh pr merge 7 --repo example/site --squash"
        self.merge(2, plain, says="--match-head-commit")
        self.merge(2, plain + " --match-head-commit " + "0" * 40, says="--match-head-commit")
        self.merge(2, plain + " --auto --match-head-commit SHA", says="automatic merge")
        self.merge(2, number=7, expectedHeadSha="0" * 40, says="expectedHeadSha")
        self.merge(2, number=7, auto=True, expectedHeadSha="SHA", says="automatic merge")
        for form in ("https://github.com/Example/Site", "github.com/example/site", "git@github.com:example/site.git"):
            self.merge(2, "gh pr merge 7 --squash --repo " + form, cwd=self.home, says="--match-head-commit")
            self.merge(0, "gh pr merge 7 --squash --match-head-commit SHA --repo " + form, cwd=self.home)

    def test_quoted_text_is_not_mistaken_for_shell_syntax(self):
        self.merge(0, "gh pr merge 7 --repo example/site --match-head-commit SHA -t 'feat!: list [a] {b} (#7)'")

    def test_the_new_alias_is_a_request_too(self):
        self.merge(2, "gh pr new --repo example/site --title x --body y")

    def test_the_gate_refuses_before_the_hook_would_time_out(self):
        gate = load_gate()
        hooks = json.loads((PLUGIN / "hooks/hooks.json").read_text())["hooks"]["PreToolUse"][0]["hooks"]
        self.assertLess(gate.SECONDS, hooks[0]["timeout"])
        with self.assertRaises(gate.OutOfTime) as caught:
            gate.out_of_time()
        self.assertNotIsInstance(caught.exception, gate.ERRORS)

    def test_merges_outside_the_policy_pass(self):
        self.merge(0, head="unlisted")
        self.merge(0, "gh pr merge 7 --repo other/place --squash", cwd=self.home)
        self.merge(0, "gh pr merge --help")
        self.merge(0, "git commit -m 'explain gh pr merge'")
        self.merge(0, "gh pr view 7 --repo example/site")
        self.merge(0, "gh pr checkout 7 && git merge main")
        self.merge(0, "gh pr list --search merge")

    def test_a_status_is_posted_only_for_a_deliverable_proof(self):
        fake = self.home / "poster"
        fake.mkdir(exist_ok=True)
        (fake / "gh").write_text('#!/bin/sh\necho "$@" >> ' + str(fake / "log") + "\n")
        (fake / "gh").chmod(0o755)
        profile = self.home / "poster.json"  # its own profile, so the shared receipt stays the latest of its kind
        profile.write_text(self.profile.read_text() + " ")
        argv = [sys.executable, "-I", PLUGIN / "scripts/post_status.py", "--tree", self.tree, "--profile", profile]
        env = dict(self.env, PATH=str(fake) + os.pathsep + self.env["PATH"])
        subprocess.run([sys.executable, "-I", PLUGIN / "scripts/verify_change.py", "--tree", self.tree, "--profile",
                        profile, "--base", "refs/remotes/origin/main"], env=env, check=True, capture_output=True)
        other = subprocess.run([*argv, "--base", "refs/remotes/origin/main"], env=env, capture_output=True, text=True)
        self.assertEqual((other.returncode, (fake / "log").exists()), (2, False))
        self.assertIn("not the profile enrolled", other.stderr)
        self.entry["sha256"] = hashlib.sha256(profile.read_bytes()).hexdigest()
        self.save()
        good = subprocess.run([*argv, "--base", "refs/remotes/origin/main"], env=env, capture_output=True, text=True)
        self.assertEqual(good.returncode, 0, good.stderr)
        self.assertIn("state=success", (fake / "log").read_text())
        (fake / "log").unlink()
        self.project["repo"] = "example/other"  # a repository nested in the workspace is not the enrolled one
        self.save()
        nested = subprocess.run([*argv, "--base", "refs/remotes/origin/main"], env=env, capture_output=True, text=True)
        self.assertEqual((nested.returncode, (fake / "log").exists()), (2, False))
        self.assertIn("not the enrolled GitHub repository", nested.stderr)
        self.project["repo"] = "example/site"
        self.save()
        bad = subprocess.run([*argv, "--base", "HEAD"], env=env, capture_output=True, text=True)
        self.assertEqual((bad.returncode, (fake / "log").exists()), (2, False))

    def test_missing_and_wrong_profile(self):
        self.entry["receipt"] = str(self.home / "absent")
        self.save()
        self.invoke(2)
        self.entry.update(receipt=str(self.receipt), sha256="0"*64)
        self.save()
        self.invoke(2, None)

    def test_dirty_and_stale(self):
        dirty = self.tree / "untracked.txt"
        dirty.write_text("unreviewed")
        try:
            self.invoke(2)
            self.invoke(2, None)
        finally:
            dirty.unlink()
        def move(ref):
            subprocess.run(["git", "-C", self.tree, "update-ref", "refs/remotes/origin/main", ref],
                           check=True, env=self.env)
        try:
            move("HEAD")
            self.invoke(2)
            self.invoke(2, None)
        finally:
            move("HEAD^")

    def test_failed_and_modified_evidence(self):
        for name, content in (("proof.json", json.dumps(dict(
                json.loads((self.receipt / "proof.json").read_text()), status="FAIL"))),
                ("0.out", "wrong")):
            artifact = self.receipt / name
            original = artifact.read_bytes()
            try:
                artifact.write_text(content)
                self.invoke(2)
                self.invoke(2, None)
            finally:
                artifact.write_bytes(original)

    def test_changed_head_with_matching_tracking_ref(self):
        def git(*args):
            subprocess.run(["git", "-C", self.tree, *args], check=True, env=self.env)
        self.project["branches"]["earlier"] = self.entry
        self.save()
        git("checkout", "-q", "-b", "earlier", "HEAD^")
        try:
            git("update-ref", "refs/remotes/origin/earlier", "HEAD")
            self.invoke(2, COMMAND.replace("fix", "earlier"))
            self.invoke(2, None, head="earlier")
        finally:
            git("checkout", "-q", "fix")

    def test_unpublished_head(self):
        def move(ref):
            subprocess.run(["git", "-C", self.tree, "update-ref", "refs/remotes/origin/fix", ref],
                           check=True, env=self.env)
        try:
            move("HEAD^")
            self.invoke(2)
            self.invoke(0, None)
        finally:
            move("HEAD")

    def test_wrong_request(self):
        for cmd in (COMMAND.replace("example/site","elsewhere/site"), COMMAND+" --base main",
                    "cd /tmp && "+COMMAND, COMMAND.replace("fix","other"), "gh pr create",
                    COMMAND.replace("--head fix", "--body '--head fix'")):
            self.invoke(2, cmd)
        self.invoke(2, None, base="release")
        self.invoke(2, None, head="other")
        self.invoke(2, None, environmentId="other")

    def test_enrolled_repository_from_another_workspace(self):
        self.entry["receipt"] = str(self.home / "missing")
        self.save()
        for option in ["--repo example/site", "--repo=EXAMPLE/site", "-R example/site",
                       "-Rexample/site", "--repo github.com/example/site"]:
            with self.subTest(option=option):
                self.invoke(2, COMMAND.replace("--repo example/site", option), cwd=self.home)
        self.invoke(2, "gh -R example/site pr create --head fix --base main", cwd=self.home)
        self.invoke(0, "gh pr create --repo other/site --title 'example/site'", cwd=self.home)

    def test_only_standalone_help_skips_proof(self):
        self.entry["receipt"] = str(self.home / "absent")
        self.save()
        for flag in ("--help", "-h"):
            help_cmd = "gh pr create " + flag
            with self.subTest(flag=flag):
                self.invoke(0, help_cmd, cwd=self.workspace)
                self.invoke(2, help_cmd + " && " + COMMAND)
                self.invoke(2, COMMAND + " --body " + flag)
        self.invoke(2)
        self.invoke(2, None)

    def test_mention_in_quoted_text_is_not_a_request(self):
        # Without proof, only a real request may be refused.
        self.entry["receipt"] = str(self.home / "absent")
        self.save()
        for cmd in ("git commit -m 'fix: let gh pr create --help through'",
                    "printf '%s\\n' 'blocked on gh pr create' >> notes.txt",
                    'echo "gh pr create"'):
            with self.subTest(cmd=cmd):
                self.invoke(0, cmd)
        for cmd in ("bash -c '" + COMMAND + "'", 'sh -c "' + COMMAND + '"',
                    'eval "' + COMMAND + '"', "true;" + COMMAND, "env " + COMMAND,
                    "/usr/local/bin/gh pr create --head fix",
                    # Text handed to the hook as input. Nothing here is executed.
                    "python3 -c \"import os; os.system('" + COMMAND + "')\"",
                    'echo "unbalanced && ' + COMMAND,
                    # Substitution, indirection and non-allowlisted programs fail closed.
                    'echo "$(' + COMMAND + ')"', 'echo "`' + COMMAND + '`"',
                    "x=gh; $x pr create --head fix", "awk 'BEGIN{print \"gh pr create\"}'",
                    "git -c core.editor='gh pr create' commit", "echo ok && make 'gh pr create'",
                    # Allowlisted output must not flow into anything that could run it.
                    "echo '" + COMMAND + "' | sh", "printf '%s' '" + COMMAND + "' | xargs -0 sh -c",
                    "echo '" + COMMAND + "'; sh", "echo '" + COMMAND + "' > >(sh)",
                    "echo '" + COMMAND + "' &> /dev/null & sh",
                    # A newline separates commands even though the lexer treats it as space.
                    "echo 'gh pr create'\n" + COMMAND, "echo 'gh pr create'\r\n" + COMMAND,
                    "echo note gh pr create --head fix",
                    # Characters the lexer drops or reads differently from the shell.
                    "echo 'gh pr create' x#; " + COMMAND, "echo 'gh pr create' \\; x",
                    "echo 'gh pr create' {a,b}"):
            with self.subTest(cmd=cmd):
                self.invoke(2, cmd)

    def test_no_effect_on_other_work(self):
        for cmd in ("gh pr view", "git push origin fix", "gh pr list"):
            self.invoke(0, cmd)
        self.invoke(0, COMMAND.replace("example/site", "other/site"), cwd=self.home)
        self.policy.unlink()
        self.invoke(0, "gh pr create")
