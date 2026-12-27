"""What the guard decides about a command, without running it: /usr/bin/python3 -B tests/test_reading.py

The allowed commands are shortened from ones the guard refused between 2026-11-09 and 2026-12-22."""
import os
import subprocess
import sys
import tempfile
import unittest

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "hooks", "sandbox"))
import reading  # noqa: E402
import run  # noqa: E402

POLICY = {"containers": [], "guardFiles": [], "guardPatterns": []}


def git(*args):
    subprocess.run(["git", "-c", "user.email=e@example.com", "-c", "user.name=e", *args], check=True, capture_output=True)


class Decisions(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.p = os.path.realpath(cls.tmp.name) + "/p"
        cls.w, cls.m = cls.p + "/worktrees", cls.p + "/worktrees/main"
        os.makedirs(cls.w)
        git("init", "-q", "-b", "main", cls.m)
        git("-C", cls.m, "commit", "-q", "--allow-empty", "-m", "chore: start")
        git("-C", cls.m, "worktree", "add", "-q", "../feat", "-b", "feature/t")
        cls.every = {cls.m}

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def why(self, command, cwd):
        seen = reading.read(command, cwd, run.absolute)
        return (run.governed_pushes(seen, self.every) or run.head_violation(seen, cwd, self.every)
                or run.guard_violation(command, seen, cwd, POLICY, self.every) or run.moves_in(seen, self.every))

    def test_allowed(self):
        m, w, f = self.m, self.w, self.w + "/feat"
        for cwd, command in [
            (w, "git -C main worktree remove feat && git -C main branch -D feature/t"),
            (self.p, "git -C worktrees/main worktree remove worktrees/feat 2>&1"),
            (w, "git -C main worktree remove feat --force && echo removed"),
            (w, 'for n in a feat; do b=$(git -C $n branch --show-current); git -C main worktree remove --force $n && git -C main branch -D "$b"; done'),
            (m, "S=/private/tmp/x; rm -rf $S/base $S/head; mkdir -p $S/base; git archive HEAD config | tar x -C $S/base"),
            (m, "N=/private/tmp/x/netrc; curl -s -o $N.html https://example.com; rm -f $N.html"),
            (m, "for w in a feat; do rm -f ../$w/.claude/p.jsonl && rmdir ../$w/.claude && git worktree remove ../$w; done"),
            (w, "cd main && ddev exec \"php -l /tmp/x.php; rm -f /tmp/x.php\" 2>&1 | tail -3"),
            (m, "git worktree add ../new -b fix/new --no-track origin/main 2>&1 | tail -2 && cd ../feat && git cherry-pick 312c5c91 2>&1 | tail -2"),
            (w, "set -e\n(cd feat && git status --short | grep -v x || true; git rebase -q origin/x)\necho ---\n(cd feat && git rebase -q y)"),
            (f, "git add -A && git commit -q -m \"feat: x\n\nPublishes now pass (always); exec `date`\" && git log -1\ngit -C ../main worktree list | head"),
            (f, "git -C ../main worktree add -q --detach ../sweep origin/main && cat > ../sweep/T.java <<'EOF'\nint f() { return (1); }\nEOF"),
            (m, "cat > /private/tmp/mk.sh <<'E'\ngit push -q origin main\ngit commit -m x\nE\nchmod +x /private/tmp/mk.sh"),
            (m, "echo 'git push origin main'; grep -rn 'git commit' ."),
            (m, "git log --grep='git push origin main' # git commit"),
            (m, f"T=$(mktemp); ls {m} > $T; rm -f \"$T\""),
            (m, f"T=$(mktemp -d); ls {m}; cd $T && git init -q && git commit -m x; rm -rf \"$T\""),
            (m, f"ls {m} | while read f; do rm -f \"$f\"; done"),
            (m, f"ls {m}; find vendor -type f -delete"),
            (m, "bash -c 'cat' <<'E'\ngit commit -m x\nE"),
            (w, "find main -name '*.log' -delete; find main/vendor -name x -exec rm {} +"),
            (m, "cat <<'E' > /private/tmp/x; sh /private/tmp/y\ngit commit -m x\nE"),
            (m, "git pull --ff-only && git fetch origin && git status"),
            (m, "git branch | sort | tee /tmp/br.$$ | tail -60; echo $(wc -l < /tmp/br.$$); rm /tmp/br.$$; ls ~/.config | head"),
            (m, "B=main; git log -1; rm -f ${TMPDIR:-/tmp}/list.$$"),
        ]:
            with self.subTest(command=command):
                self.assertIsNone(self.why(command, cwd))

    def test_refused(self):
        m, w, f = self.m, self.w, self.w + "/feat"
        for cwd, command in [
            (m, "git commit -m x"),
            (f, "cd ../main && git commit -m x"),
            (f, "(cd ../main && git commit -m x)"),
            (f, "cd ../main; (cd ../feat; git status); git commit -m x"),
            (w, "D=main; cd $D && git commit -m x"),
            (w, "for d in feat main; do git -C $d rebase origin/x; done"),
            (w, "for d in feat main; do (cd $d && git commit -m x); done"),
            (f, "cd ../main | cat; git commit -m x"),
            (f, "cd $(git worktree list | head -1 | cut -d' ' -f1) && cd ../main && git commit -m x"),
            (m, "bash -c 'git commit -m x'"),
            (m, "zsh -lc \"git commit -m x\""),
            (m, "sh <<'E'\ngit commit -m x\nE"),
            (m, "echo \"$(git commit -m x)\""),
            (m, "echo `git commit -m x`"),
            (m, "eval \"git commit -m x\""),
            (m, "FOO=1 env BAR=2 git commit -m x"),
            (m, "if true; then git commit -m x; fi"),
            (m, "true &&\\\n git commit -m x"),
            (m, "f() { git commit -m x; }; f"),
            (m, "/usr/bin/git commit -m x > /dev/null 2>&1"),
            (m, "git 'commit' -m x"),
            (f, "git push origin HEAD:main"),
            (f, "B=main; git push origin HEAD:$B"),
            (f, "git push origin \"HEAD:refs/heads/main\" 2>&1 | tail -1"),
            (f, "gh pr merge 1 --admin --squash"),
            (f, "gh api -X PATCH repos/o/r/git/refs/heads/main -f sha=x"),
            (w, "git -C feat worktree remove main"),
            (w, "git -C feat worktree remove ../main --force"),
            (f, "git worktree remove main"),
            (m, "git worktree remove ."),
            (w, "rm -rf main"),
            (w, "rm -rf ./main/"),
            (m, "rm -rf ../main"),
            (m, "rm -rf .git"),
            (w, "D=main; rm -rf $D"),
            (w, "for d in feat main; do rm -rf $d; done"),
            (w, "cd feat; rm -rf ../main"),
            (w, "mv main old"),
            (w, "echo main | xargs rm -rf"),
            (w, f"sudo rm -rf {m}"),
            (w, "bash -c 'rm -rf main'"),
            (w, "rtk rm -rf main"),
            (w, "[[ -d main ]] && rm -rf main"),
            (w, "if [[ -d main && ( 1 < 2 ) ]]; then rm -rf main; fi"),
            (f, "[[ -d ../main ]] && cd ../main && git commit -m x"),
            (f, "[[ a == a ]]&& git fetch && git push origin main"),
            (f, "mkdir -p main && git worktree remove main"),
            (w, "time -p rm -rf main"),
            (w, "timeout -s KILL 5 rm -rf main"),
            (w, "find main -maxdepth 0 -exec rm -rf {} +"),
            (w, "find main -delete"),
            (m, "echo 'git commit -m x' | sh"),
            (m, "printf 'cd .\\ngit commit -m x' | bash -s"),
            (m, "cat <<'E' | sh\ngit commit -m x\nE"),
            (m, "bash <<< 'git commit -m x'"),
            (m, "bash -euo pipefail <<'E'\ngit commit -m x\nE"),
            (m, "bash --norc <<'E'\ngit commit -m x\nE"),
            (m, "bash -s arg <<'E'\ngit commit -m x\nE"),
            (m, "echo git commit -m x | sh"),
            (m, "printf '%s\\n' 'cd .' 'git commit -m x' | sh"),
            (w, "find main -type f -delete"),
            (m, "find . -not -name x -delete"),
            (w, f"ls -d {m} | while read d; do rm -rf \"$d\"; done"),
        ]:
            with self.subTest(command=command):
                self.assertIsNotNone(self.why(command, cwd))

    def test_a_move_into_main_keeps_the_only_copy(self):
        m, w = self.m, self.w
        with open(m + "/.git/info/exclude", "a") as handle:
            handle.write("*.log\n")
        for cwd, command in [(w, "mv /tmp/only.md main/"), (w, f"mv -f /tmp/only.md {m}/docs.md"), (w, "mv -t main/docs /tmp/a.md /tmp/b.md"),
                             (m, "mv ../feat/x.md ."), (m, "mv kept.log notes.md"), (w, "for f in a b; do mv $f main/; done"),
                             (w, "D=main; mv /tmp/only.md $D/")]:
            with self.subTest(command=command):
                self.assertIn("would lose it", self.why(command, cwd) or "")
        for cwd, command in [(w, "mv /tmp/x.log main/"), (m, "mv /tmp/x.md ../feat/"), (w, "cp /tmp/only.md main/"),
                             (m, "mv a.log b.log"), (m, "echo mv /tmp/x.md ."), (w, "mv a.md feat/; ls main")]:
            with self.subTest(command=command):
                self.assertIsNone(self.why(command, cwd))

    def test_never_fails(self):
        for command in ["", "'", '"', "$(", "`", "((", "a <<", "a <<E", ")", "${", "[[ a < b ]]", "x=(a b)", "case x in a) b;; esac",
                        "$'\\", "\\", "cd", "cd -", "for", "|", "&&&", "git", "git -C", "xargs", "timeout", "\x00", "$(" * 60]:
            with self.subTest(command=command):
                self.why(command, self.m)

    def test_missing_repository_is_not_watched(self):
        gone = self.p + "/gone/main"
        os.makedirs(gone)
        with open(gone + "/.git", "w") as handle:
            handle.write("gitdir: /nonexistent/worktrees/main\n")
        self.assertFalse(run.readable(gone))
        self.assertTrue(run.readable(self.m))

    def test_temporary_fixture(self):
        self.assertTrue(run.scratch("/private/tmp/x/main", set()))
        self.assertFalse(run.scratch("/private/tmp/x/main", {"/private/tmp/x/main"}))
        self.assertFalse(run.scratch("/Users/someone/Sites/p/worktrees/main", set()))


if __name__ == "__main__":
    unittest.main()
