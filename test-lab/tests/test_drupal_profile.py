"""Offline checks for composing shared Drupal verification profiles."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import drupal_profile as profile


class Profiles(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name).resolve()
        self.tree = self.root / "ticket"
        self.tree.mkdir()
        (self.tree / ".git").touch()
        self.out = self.root / "review.json"
        self.spec = self.root / "mobile.spec.cjs"
        self.spec.write_text("reviewed")
        self.shared = dict(checks=[
            dict(name="local", kind="command", argv=["check", "{project}", "{branch}", "{base}"]),
            dict(name="unit", kind="junit", argv=["unit"], cases=["example/test"])],
            browser=dict(name="mobile", kind="playwright", argv=["playwright", "test"],
                         cases=["mobile/page"], artifacts=["*/mobile.png"],
                         inputs={str(self.spec): profile.digest(self.spec)}))
        self.ticket = dict(project="example-fix", branch="fix/example", paths=["src/*"],
                           before=[dict(name="compile", kind="assert", argv=["lint"], expect="ok")])

    def prepare(self, files=("src/a",)):
        with patch.object(profile, "git", side_effect=[str(self.tree), "fix/example"]), \
                patch.object(profile, "snapshot", return_value=dict(files=files, dirty=False)):
            profile.prepare(self.tree, "HEAD^", self.shared, self.ticket, self.out)

    def test_order_bindings_and_pinned_helpers(self):
        self.prepare()
        checks = json.loads(self.out.read_text())["checks"]
        self.assertEqual([c["kind"] for c in checks], [
            "preflight", "assert", "command", "junit", "preflight", "playwright", "assert"])
        self.assertEqual(checks[2]["argv"], ["check", "example-fix", "fix/example", "{base}"])
        self.assertIn("TEST_LAB_ORIGIN=https://example-fix.ddev.site", checks[-2]["argv"])
        self.assertEqual(checks[-1]["observe_after"], "mobile")
        for c in (checks[0], checks[-3], checks[-1]):
            self.assertIn(str(profile.PROBE), c["inputs"])
        with self.assertRaises(FileExistsError):
            self.prepare()

    def test_scope_and_drift(self):
        for files in [[], ["other"], ["src/a", "other"]]:
            with self.assertRaises(ValueError):
                self.prepare(files)
        self.spec.write_text("changed")
        with self.assertRaisesRegex(ValueError, "input changed"):
            self.prepare()
        self.assertFalse(self.out.exists())

    def test_identity(self):
        for field, value in [("branch", "main"), ("branch", "wrong"), ("project", "not a name")]:
            with self.subTest(field=field), self.assertRaises(ValueError):
                self.ticket.update(branch="fix/example", project="example-fix")
                self.ticket[field] = value
                self.prepare()
        self.assertFalse(self.out.exists())

    def test_missing_or_unscoped_checks(self):
        self.ticket["before"][0]["paths"] = ["other"]
        with self.assertRaises(ValueError):
            self.prepare()
        del self.ticket["before"]
        self.shared["browser"].pop("artifacts")
        with self.assertRaises(ValueError):
            self.prepare()
        self.assertFalse(self.out.exists())
