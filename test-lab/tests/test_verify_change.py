"""Offline regressions for the local change verifier."""
import datetime as dt
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "test-lab/scripts"))
import verify_change as v


class Reports(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.out = Path(tmp.name) / "out"

    def test_junit(self):
        check = dict(kind="junit", cases=["Site/route"])
        for content, count, ok in [("", 1, True), ("<skipped/>", 1, False),
                                   ("<failure/>", 1, False), ("", 2, False)]:
            self.out.write_text(f'<testsuite tests="{count}"><testcase classname="Site" name="route">'
                                f'{content}</testcase></testsuite>')
            if ok:
                self.assertEqual(v.assess(check, 0, self.out), "PASS")
            else:
                with self.assertRaises(ValueError):
                    v.assess(check, 0, self.out)

    def test_empty_report(self):
        self.out.write_text('<testsuite tests="0"/>')
        with self.assertRaises(ValueError):
            v.assess(dict(kind="junit", cases=["Site/route"]), 0, self.out)

    def test_browser(self):
        check = dict(kind="playwright", cases=["visual/home"])
        test = dict(projectName="visual", expectedStatus="passed", status="expected",
                    results=[dict(status="passed")])
        for changes in [{}, {"status":"flaky"}, {"results":[]}, {"expectedStatus":"failed"},
                        {"results":test["results"] * 2}, {"projectName":"setup"},
                        {"results":[dict(status="skipped")]}]:
            report = dict(errors=[], stats=dict(expected=1, skipped=0, unexpected=0, flaky=0),
                          suites=[dict(specs=[dict(title="home", tests=[test | changes])])])
            self.out.write_text(json.dumps(report))
            if changes:
                with self.assertRaises(ValueError):
                    v.assess(check, 0, self.out)
            else:
                self.assertEqual(v.assess(check, 0, self.out), "PASS")

    def test_unknown_or_empty_rules(self):
        row = dict(name="demo", paths=["src/*"], argv=["example"], kind="junit", cases=[])
        for extra in [{}, {"cases":["x","x"]}, {"kind":"other"}, {"timeout":-1}, {"arg":[] }]:
            with self.assertRaises(ValueError):
                v.select({"checks":[row | extra]}, ["src/a"])

    def test_required_screenshot(self):
        folder = self.out.parent
        check = {"artifacts": ["*/mobile.png"]}
        path = folder / "0.artifacts/case/mobile.png"
        path.parent.mkdir(parents=True)
        for present in (False, True):
            if present:
                path.touch()
            with self.assertRaisesRegex(ValueError, "every run, including passing ones"):
                v.required_artifacts(check, folder, 0, v.artifacts(folder, 0))
        path.write_bytes(b"example")
        v.required_artifacts(check, folder, 0, v.artifacts(folder, 0))

    def test_partial_diagnostic(self):
        self.out.write_text("PARTIAL | known failure")
        self.assertEqual(v.assess({"kind":"assert"}, 3, self.out), "PARTIAL")
        self.assertEqual(v.assess({"kind":"command"}, 3, self.out), "FAIL")
        self.out.write_text("ordinary exit 3")
        self.assertEqual(v.assess({"kind":"assert"}, 3, self.out), "FAIL")

    def test_scope(self):
        one = dict(name="lint", paths=["*"], argv=["lint"], kind="command")
        two = dict(name="test", paths=["src/*"], argv=["test"], kind="assert", expect="ok")
        self.assertEqual(v.select({"checks":[one,two]}, ["src/a","other"]), ([one,two],["other"]))
        self.assertEqual(v.select({"checks":[two]}, ["other"]), ([],["other"]))


def playwright(rows):
    """A report for {title: status or (error message, actual image path)}."""
    tests = []
    for title, row in rows.items():
        ok = row == "passed"
        result = dict(status=row if isinstance(row, str) else "failed", errors=[], attachments=[])
        if not isinstance(row, str):
            result["errors"] = [dict(message=row[0])]
            if row[1]:
                result["attachments"] = [dict(name=title + "-actual.png", path=str(row[1]))]
        tests.append(dict(title=title, tests=[dict(projectName="visual", expectedStatus="passed",
                                                   status="expected" if ok else "unexpected", results=[result])]))
    good = sum(r == "passed" for r in rows.values())
    return json.dumps(dict(errors=[], stats=dict(expected=good, unexpected=len(rows) - good, skipped=0, flaky=0),
                           suites=[dict(specs=tests)]))


class Compare(unittest.TestCase):
    """A failure is excused only when the base commit fails in the same way (#173)."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.base, self.out = self.tmp / "base", self.tmp / "out"
        self.base.mkdir()
        for name in ("same", "other"):
            (self.tmp / (name + ".png")).write_bytes(name.encode())
        self.check = dict(name="pages", kind="playwright", compare="base",
                          cases=["visual/home", "visual/about", "visual/login"])

    def ran(self, text, code=1, check=None):
        (self.base / "0.out").write_text(text)
        (self.base / "proof.json").write_text(json.dumps(dict(checks=[dict(
            name=(check or self.check)["name"], code=code, logs={"0.out": v.digest(self.base / "0.out")})])))

    def judge(self, text, code=1, check=None, **extra):
        self.out.write_text(text)
        return v.judge(check or self.check, code, self.out, self.base, **extra)

    def test_same_image_is_known_and_another_image_is_new(self):
        shot = lambda name: ("differs", self.tmp / (name + ".png"))
        self.ran(playwright({"home": shot("same"), "about": shot("same"), "login": "passed"}))
        got = self.judge(playwright({"home": shot("same"), "about": shot("other"), "login": "passed"}))
        self.assertEqual((got["known"], got["new"]), (["visual/home"], ["visual/about"]))

    def test_same_error_on_another_host_is_known(self):
        error = lambda host, ms: ("expected 200 for https://%s/x after %sms" % (host, ms), None)
        self.ran(playwright({"home": error("base.test", 10), "about": "passed", "login": "passed"}))
        rows = {"home": error("branch.test", 25), "about": "passed", "login": "passed"}
        self.assertEqual(self.judge(playwright(rows))["new"], [])
        rows["home"] = ("expected 500", None)
        self.assertEqual(self.judge(playwright(rows))["new"], ["visual/home"])

    def test_another_page_is_new_and_another_checkout_is_not(self):
        said = lambda tree, page: ("%s/t.spec.ts:3 expected /account/settings, got %s (https://a.test%s)" % (tree, page, page), None)
        rows = lambda error: playwright({"home": error, "about": "passed", "login": "passed"})
        self.ran(rows(said("/Users/me/site/worktrees/base", "/account/login")))
        self.assertEqual(self.judge(rows(said("/Users/me/site/worktrees/fix", "/account/login")))["new"], [])
        self.assertEqual(self.judge(rows(said("/Users/me/site/worktrees/fix", "/account/logout")))["new"], ["visual/home"])

    def test_nothing_is_excused_when_cases_did_not_run(self):
        bad = ("no login", None)
        for rows in ({"home": bad, "about": "skipped", "login": "skipped"},   # setup failed, the rest never ran
                     {"home": bad, "about": bad, "login": bad},               # nothing passed
                     {"home": bad, "about": "passed"}):                       # a case is missing
            self.ran(playwright(rows))
            self.assertIsNone(self.judge(playwright(rows)), rows)

    def test_a_pass_on_the_base_or_no_base_run_excuses_nothing(self):
        rows = playwright({"home": ("broken", None), "about": "passed", "login": "passed"})
        self.ran(playwright({"home": "passed", "about": "passed", "login": "passed"}), code=0)
        self.assertEqual(self.judge(rows)["new"], ["visual/home"])
        self.out.write_text(rows)
        self.assertEqual(v.judge(self.check, 1, self.out, None)["new"], ["visual/home"])

    def test_edited_base_evidence_is_refused(self):
        rows = playwright({"home": ("broken", None), "about": "passed", "login": "passed"})
        self.ran(rows)
        (self.base / "0.out").write_text(rows + " ")
        with self.assertRaisesRegex(ValueError, "base evidence changed"):
            self.judge(rows)

    def test_configuration_drift_must_be_the_same_drift(self):
        check = dict(name="config", kind="assert", expect="{}", compare="base")
        self.ran('{"a": 1}', 0, check)
        self.assertEqual(self.judge('{"a": 1}', 0, check)["new"], [])
        self.assertEqual(self.judge('{"a": 1, "b": 2}', 0, check)["new"], ["config"])
        self.assertIsNone(self.judge('{"a": 1}', 1, check))

    def test_phpunit_failures_compare_by_case_and_text(self):
        check = dict(name="unit", kind="junit", cases=["A/one", "A/two"], compare="base")
        xml = '<testsuite><testcase classname="A" name="one"><failure type="E">%s</failure></testcase>' \
              '<testcase classname="A" name="two"/></testsuite>'
        self.ran(xml % "wrong in /var/www/a/x.php", 1, check)
        self.assertEqual(self.judge(xml % "wrong in /var/www/b/x.php", 1, check)["known"], ["A/one"])
        self.assertEqual(self.judge(xml % "another", 1, check)["new"], ["A/one"])
        self.assertIsNone(self.judge(xml % "wrong", 255, check))

    def test_quarantine_ends_and_needs_a_reason(self):
        day = dt.date(2027, 1, 10)
        row = dict(case="visual/home", until="2027-01-20", why="height varies between runs")
        check = dict(self.check, quarantine=[row])
        rows = playwright({"home": ("flaky", None), "about": "passed", "login": "passed"})
        self.ran(playwright({"home": "passed", "about": "passed", "login": "passed"}), code=0)
        self.assertEqual(self.judge(rows, check=check, today=day)["quarantined"], {"visual/home": "2027-01-20"})
        self.assertEqual(self.judge(rows, check=check, today=dt.date(2027, 1, 21))["new"], ["visual/home"])
        for bad in (dict(row, until="2027-03-01"), dict(row, why=" "), dict(row, case="visual/none"),
                    {k: row[k] for k in ("case", "until")}):
            with self.assertRaises(ValueError):
                v.quarantined(dict(check, quarantine=[bad]), check["cases"], day)

    def test_verdict_is_a_sentence_with_a_next_step(self):
        row = dict(status="FAIL", code=1, new=["a", "b", "c", "d"], known=["e"])
        said = v.verdict(dict(self.check, hint="open the report"), row, dict(baseline="x"))
        self.assertEqual(said, "pages: 4 new failures (a, b, c and 1 more), plus 1 the base commit also has. "
                               "Next: open the report")
        self.assertIn("no run to compare with", v.verdict(self.check, row, {}))


class Checkout(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.home = Path(tmp.name).resolve()
        cls.repo = cls.home / "fixture"
        # Reuse two real revisions without editing the source checkout or creating commits.
        revision = subprocess.check_output(["git","-C",ROOT,"rev-parse","HEAD"], text=True).strip()
        subprocess.run(["git","clone","--quiet","--local","--no-checkout",ROOT,cls.repo],check=True)
        subprocess.run(["git","-C",cls.repo,"checkout","--quiet","--detach",revision],check=True)
        cls.profile = cls.home / "profile.json"

    def setUp(self):
        self.check = dict(name="behavior", kind="assert", paths=["*"],
                          argv=[sys.executable,"-c","print('right')"], expect="right")

    def execute(self, expected, *extra, checks=None):
        self.profile.write_text(json.dumps({"checks": checks if checks is not None else [self.check]}))
        p = subprocess.run([sys.executable, v.__file__, "--tree",self.repo / "test-lab",
                            "--profile", self.profile, "--base","HEAD^", *extra],
                           env=dict(os.environ, HOME=str(self.home)), capture_output=True,
                           text=True, timeout=25)
        self.assertEqual(p.returncode, expected, p.stdout + p.stderr)
        if not extra:
            folder = Path(p.stdout.strip().split(" | ")[-1])
            proof = json.loads((folder / "proof.json").read_text())
            self.assertEqual(v.CODES[proof["status"]], expected)
            return folder, proof

    def test_red_green_red(self):
        self.check["expect"] = "wrong"
        first, _ = self.execute(1)
        self.check["expect"] = "right"
        second, _ = self.execute(0)
        self.execute(0, "--verify", second)
        self.assertNotEqual(first, second)
        self.check["expect"] = "wrong"
        self.execute(2, "--verify", second)
        self.execute(1)

    def test_delivery_latest_and_dirty_replay(self):
        self.check["name"] = "delivery"
        first, _ = self.execute(0)
        second, _ = self.execute(0)
        self.execute(0, "--verify", first)
        self.execute(2, "--verify", first, "--delivery")
        self.execute(0, "--verify", second, "--delivery")
        dirty = self.repo / "local-replay"
        dirty.write_text("edited")
        try:
            self.execute(3)
            self.execute(2, "--verify", second, "--delivery")
        finally:
            dirty.unlink()
        self.execute(0, "--verify", second, "--delivery")

    def test_in_progress_check_supersedes_receipt(self):
        # The check itself probes the old receipt while the new attempt is running.
        pointer = self.home / "previous"
        script = """import pathlib,sys,subprocess
pointer = pathlib.Path(sys.argv[1])
if pointer.exists():
    result = subprocess.run(sys.argv[2:] + [pointer.read_text(), '--delivery'],
                            capture_output=True, text=True, timeout=5)
    if result.returncode != 2 or 'newer attempt' not in result.stderr:
        raise SystemExit(1)
print('right')"""
        self.check["argv"] = [sys.executable, "-c", script, str(pointer), sys.executable,
                              v.__file__, "--profile", str(self.profile), "--base", "HEAD^", "--verify"]
        folder, _ = self.execute(0)
        pointer.write_text(str(folder))
        latest, _ = self.execute(0)
        self.execute(0, "--verify", latest, "--delivery")

    def test_dirty_and_changed_artifact(self):
        folder, _ = self.execute(0)
        extra = self.repo / "untracked.txt"
        extra.write_text("new")
        try:
            self.execute(2, "--verify", folder)
            self.execute(3)
        finally:
            extra.unlink()
        (folder / "0.out").write_text("right\n\n")
        self.execute(2, "--verify", folder)

    def test_shared_evidence(self):
        self.check["argv"] = [sys.executable, "-c",
            "import sys,pathlib; (pathlib.Path(sys.argv[1])/'cursor').write_text('begin'); print('right')",
            "{evidence}"]
        folder, _ = self.execute(0)
        self.execute(0, "--verify", folder)
        (folder / "cursor").unlink()
        self.execute(2, "--verify", folder)

    def test_local_revert_still_runs_committed_checks(self):
        # Revert one committed path completely, without touching the index.
        path = v.git(self.repo, "diff", "--name-only", "HEAD^", "HEAD").splitlines()[0]
        self.check.update(paths=[path], expect="wrong")
        try:
            v.git(self.repo, "restore", "--source=HEAD^", "--worktree", "--", path)
            _, proof = self.execute(1)
            self.assertEqual(proof["planned"], ["behavior"])
            self.check["expect"] = "right"
            self.execute(3)
        finally:
            v.git(self.repo, "restore", "--worktree", "--", path)

    def test_wrong_revision(self):
        folder, _ = self.execute(0)
        revision = v.git(self.repo, "rev-parse", "HEAD")
        try:
            subprocess.run(["git","-C",self.repo,"checkout","--quiet","--detach","HEAD^"],check=True)
            self.execute(2, "--verify", folder)
        finally:
            subprocess.run(["git","-C",self.repo,"checkout","--quiet","--detach",revision],check=True)

    def test_input_digest(self):
        fixture = self.home / "fixture.txt"
        fixture.write_text("base")
        self.check["inputs"] = {str(fixture):v.digest(fixture)}
        folder, _ = self.execute(0)
        fixture.write_text("candidate")
        self.execute(2, "--verify", folder)
        self.execute(2)

    def test_observe_failed_browser_before_stopping(self):
        browser = dict(name="browser", paths=["*"], kind="playwright", cases=["mobile/page"],
                       argv=[sys.executable, "-c", "raise SystemExit(1)"])
        observer = self.check | dict(name="logs", observe_after="browser")
        checks = [browser, observer, self.check]
        for expected, status in [("right", "PASS"), ("wrong", "FAIL")]:
            observer["expect"] = expected
            folder, proof = self.execute(1, checks=checks)
            self.assertEqual([r["status"] for r in proof["checks"]], ["FAIL", status])
            self.assertEqual(proof["reason"], "browser: failed with exit code 1.")
            self.execute(2, "--verify", folder, checks=checks)
        for invalid in ([observer], [browser, observer | dict(paths=["x"])],
                        [browser, observer | dict(observe_after="other")]):
            with self.assertRaises(ValueError):
                v.select(dict(checks=invalid), ["x"])

    def test_drift_on_the_base_is_excused_and_new_drift_is_not(self):
        """End to end: the base's own full run, then a branch with the same drift, then one with more."""
        drift = self.home / "drift"
        drift.write_text("old drift")
        self.check.update(compare="base", argv=[sys.executable, "-c",
                          "import pathlib,sys;print(pathlib.Path(sys.argv[1]).read_text())", str(drift)])
        folder, proof = self.execute(1)
        self.assertIn("no run to compare with", proof["reason"])
        head = v.git(self.repo, "rev-parse", "HEAD")
        try:
            v.git(self.repo, "checkout", "--quiet", "--detach", "HEAD^")
            self.execute(1, "--all")
        finally:
            v.git(self.repo, "checkout", "--quiet", "--detach", head)
        folder, proof = self.execute(0)
        self.assertEqual(proof["reason"], "1 check passed; also failing on the base commit: behavior")
        self.execute(0, "--verify", folder, "--delivery")
        drift.write_text("old drift and new")
        worse, proof = self.execute(1)
        self.assertIn("1 new failure (behavior)", proof["reason"])
        self.execute(2, "--verify", folder, "--delivery")
        (Path(proof["state"]["baseline"]) / "0.out").write_text("old drift and new\n")
        self.execute(2, "--verify", folder)

    def test_timeout_and_stop(self):
        slow = self.check | dict(name="slow", timeout=0.15,
            argv=[sys.executable, "-c", "import time;time.sleep(20)"])
        _, proof = self.execute(2, checks=[slow,self.check])
        self.assertEqual(len(proof["checks"]), 1)
        self.assertLess(proof["seconds"], 3)

    def test_missing_binary_and_no_checks(self):
        self.check["argv"] = ["nonexistent-test-lab-xyz"]
        self.execute(2)
        self.execute(2, checks=[])

    def test_exit_zero_alone_is_partial(self):
        self.check.pop("expect")
        self.check["kind"] = "command"
        self.execute(3)

    @unittest.skipUnless(os.environ.get("TEST_LAB_PLAYWRIGHT"), "provide local @playwright/test")
    def test_real_browser_regression(self):
        module = Path(os.environ["TEST_LAB_PLAYWRIGHT"]).resolve()
        fixture = self.repo / "dist" / "offline-browser"
        fixture.mkdir(parents=True, exist_ok=True)
        (fixture / "playwright.config.cjs").write_text(
            "module.exports={projects:[{name:'visual'}],use:{offline:true,channel:'chrome'},"
            "expect:{timeout:1200},snapshotPathTemplate:'{testDir}/baseline/{arg}{ext}'};")
        (fixture / "behavior.spec.cjs").write_text("""
const {test,expect}=require(%s);
test('heading',async ({page})=>{
  await page.setContent(require('node:fs').readFileSync('page.html','utf8'));
  await expect(page).toHaveScreenshot('heading.png');
});
""" % json.dumps(str(module)))
        page = fixture / "page.html"
        reference = fixture / "baseline/heading.png"
        page.write_text("<h1>Release</h1>")
        cli = ["node", str(module / "cli.js"), "test"]
        self.check = dict(name="browser", kind="playwright", paths=["*"], cases=["visual/heading"],
                          cwd=str(fixture.relative_to(self.repo)), argv=cli)
        for _ in range(2):
            self.execute(1)
            self.assertFalse(reference.exists())
        subprocess.run(cli + ["--update-snapshots=all"], cwd=fixture, check=True,
                       stdout=subprocess.PIPE, timeout=30)
        self.check["inputs"] = {str(reference):v.digest(reference)}
        for title, exit_code in [("Broken", 1), ("Release", 0), ("Broken", 1)]:
            page.write_text(f"<h1>{title}</h1>")
            folder, proof = self.execute(exit_code)
            print(title, proof["status"], proof["seconds"], flush=True)
            if not exit_code:
                self.execute(0, "--verify", folder)
                next((folder / "0.artifacts").rglob(".last-run.json")).unlink()
                self.execute(2, "--verify", folder)
            else:
                saved = proof["checks"][0]["artifacts"]
                self.assertTrue(any(p.endswith("trace.zip") for p in saved))
                self.assertTrue(any(p.endswith("-diff.png") for p in saved))

    def test_drover_historical_regression(self):
        """Keep the issue 138 test fixed and swap only the report implementation."""
        fix = "ce04c490a4e8a8c63bd5d83e0fdd02f1ce15d806"
        if subprocess.run(["git","-C",self.repo,"cat-file","-e",fix+"^"],
                          stderr=subprocess.DEVNULL).returncode:
            self.skipTest("historical replay needs the Drover fix and its parent")
        revision = v.git(self.repo, "rev-parse", "HEAD")
        source = "drover/scripts/report.py"
        path = self.repo / source
        self.check = dict(name="Drover mixed log report", kind="assert", paths=["drover/*"],
            cwd="drover/tests/python", argv=[sys.executable, "-B", "-c",
            "from test_report import UnparsedTypeTests as T; "
            "T('test_manifest_type_without_parser_is_skipped_in_json').debug(); "
            "print('3 events, unsupported type skipped')"],
            expect="3 events, unsupported type skipped")
        subprocess.run(["git","-C",self.repo,"checkout","--quiet","--detach",fix],check=True)
        original = path.read_bytes()
        try:
            old = subprocess.check_output(["git","-C",self.repo,"show",fix+"^:"+source])
            for version, code in [(old,1), (original,0), (old,1)]:
                path.write_bytes(version)
                folder, proof = self.execute(code)
                print("Drover", proof["status"], proof["seconds"], flush=True)
                if code:
                    self.assertIn("apache-access", (folder / "0.err").read_text())
                else:
                    self.execute(0, "--verify", folder)
        finally:
            path.write_bytes(original)
            subprocess.run(["git","-C",self.repo,"checkout","--quiet","--detach",revision],check=True)
