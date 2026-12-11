"""Offline replay of paired configuration transitions."""
import copy
import hashlib
from unittest.mock import patch
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from compare_deploy import compare, expected_config

A, B, C = ("a" * 64, "b" * 64, "c" * 64)
SITE = "system.site.yml"
FEATURE = "field.yml"
COMMON = "theme.yml"


def inventory(name, after):
    before = {SITE: A, FEATURE: A, COMMON: A}
    site = {"db-name": "db", "bootstrap": "Successful", "site": "sites/default"}
    row = dict(project=name, revision=name, snapshot=C, site=site)
    return copy.deepcopy([dict(row, attempt=1, before=before, after=after),
                          dict(row, attempt=2, before=after.copy(), after=after.copy())])


class Compare(unittest.TestCase):
    def setUp(self):
        self.base = inventory("base", {SITE: A, FEATURE: A, COMMON: B})
        self.head = inventory("head", {SITE: A, FEATURE: B, COMMON: B})

    def result(self, expected=None):
        return compare(self.base, self.head, ("base", "head"), C,
                       expected if expected is not None else {FEATURE: B}, [SITE])

    def test_same_effect_only(self):
        self.assertEqual(self.result()["shared_drift"], [COMMON])
        self.assertEqual(self.result()["branch_effect"], [FEATURE])
        self.assertFalse(self.result()["wrong_value"])
        self.head = inventory("head", {SITE: A, FEATURE: B, COMMON: C})
        self.assertEqual(self.result()["unexpected"], [COMMON])
        self.assertFalse(self.result()["shared_drift"])

    def test_changing_same_object_is_not_same_value(self):
        self.base = inventory("base", {SITE: A, FEATURE: C, COMMON: B})
        self.assertEqual(self.result()["branch_effect"], [FEATURE])
        self.assertEqual(self.result({FEATURE: C})["wrong_value"], [FEATURE])

    def test_protected_unchanged_even_on_both(self):
        for label, rows in (("head", self.head), ("base", self.base)):
            for r in rows:
                r["after"][SITE] = B
            rows[1]["before"][SITE] = B
        self.assertEqual(self.result()["protected_changes"], [SITE])

    def test_deletion(self):
        self.head = inventory("head", {SITE: A, COMMON: B})
        self.assertEqual(self.result({FEATURE: None})["wrong_value"], [])
        self.assertEqual(self.result()["wrong_value"], [FEATURE])

    def test_second_import_and_discontinuity(self):
        self.head[1]["after"][FEATURE] = A
        self.assertEqual(self.result()["unstable"], [FEATURE])
        self.head[1]["before"][FEATURE] = A
        with self.assertRaises(ValueError):
            self.result()

    def test_inconsistent_deployment_steps(self):
        for row in self.base + self.head:
            row["steps"] = ["updatedb", "config:import"]
        self.result()
        self.head[1]["steps"].reverse()
        with self.assertRaisesRegex(ValueError, "steps differ"):
            self.result()
        self.head[1].pop("steps")
        with self.assertRaisesRegex(ValueError, "steps differ"):
            self.result()

    def test_mismatched_evidence(self):
        for field, value in (("revision", "old"), ("project", "base"), ("attempt", 2),
                             ("snapshot", B), ("before", {}), ("before", {SITE: B}),
                             ("after", {SITE: "invalid"})):
            with self.subTest(field=field), self.assertRaises(ValueError):
                copy_rows = copy.deepcopy(self.head)
                copy_rows[0][field] = value
                compare(self.base, copy_rows, ("base", "head"), C, {}, [])

    def test_missing_config_path(self):
        with patch("compare_deploy.git", return_value=b""), self.assertRaises(ValueError):
            expected_config("base", "head", "missing")

    def test_git_batch(self):
        files = b"config/example file.yml\0config/removed.yml\0"
        tree = (b"100644 blob one\tconfig/example file.yml\0"
                b"100644 blob two\tconfig/system.site.yml\0")
        with patch("compare_deploy.git", side_effect=[files,tree]), \
             patch("compare_deploy.subprocess.check_output", return_value=b"one blob 4\nabc\n\n"):
            self.assertEqual(expected_config("base","head","config"),
                             {"example file.yml": hashlib.sha256(b"abc\n").hexdigest(),
                              "removed.yml": None})

    def test_unconfirmed_export(self):
        self.assertEqual(self.result({FEATURE: B, COMMON: B})["unconfirmed"], [COMMON])
