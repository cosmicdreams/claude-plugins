"""Capture preconditions and output contract, with no live database."""
import argparse
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import capture_deploy as capture


class CaptureTests(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        snapshot = Path(root.name) / "input.sql"
        snapshot.write_bytes(b"fixture")
        self.args = argparse.Namespace(snapshot=snapshot, sha256=capture.digest(snapshot),
            inventory=snapshot.parent / "reports", role="base", project="demo",
            site="sites/default", revision="a"*40, step=["updatedb", "config:import"])

    def test_wont_import_into_existing_database(self):
        with patch.object(capture, "identity"), patch.object(capture, "run", return_value="db\t32"), \
                patch.object(capture.subprocess, "run") as command:
            with self.assertRaisesRegex(ValueError, "empty local"):
                capture.capture(self.args)
            command.assert_not_called()

    def test_snapshot_changed(self):
        self.args.snapshot.write_text("different")
        with patch.object(capture, "identity") as identity:
            with self.assertRaisesRegex(ValueError, "snapshot mismatch"):
                capture.capture(self.args)
            identity.assert_not_called()

    def test_bad_inventory(self):
        for value in ["", "wrong", ("f"*64+"  ./system.site.yml\n")*2,
                      "f"*64+"  ./system.site.yml\n"+"b"*64+"  ./../outside.yml"]:
            with self.subTest(value=value), patch.object(capture, "run", return_value=value):
                with self.assertRaises(ValueError):
                    capture.inventory()

    def test_reject_unknown_steps_before_import(self):
        for steps in ([], ["other"], ["updatedb", "unreviewed"]):
            self.args.step = steps
            with patch.object(capture, "run") as command:
                with self.assertRaisesRegex(ValueError, "deployment steps"):
                    capture.capture(self.args)
                command.assert_not_called()

    def test_collection_inventory(self):
        data = "a"*64+"  ./system.site.yml\n"+"b"*64+"  ./language/es/system.site.yml"
        with patch.object(capture, "run", return_value=data) as command:
            self.assertEqual(capture.inventory()["language/es/system.site.yml"], "b"*64)
            command.assert_called_once_with("drush", "php:eval", capture.INVENTORY)

    def test_two_rehearsals(self):
        site = {"site":"sites/default", "db-name":"db", "drupal-version":"11.5.0",
                "bootstrap":"Successful"}
        lock = b'{"packages":[{"name":"drupal/core","version":"11.5.0"}]}'
        inventory = "c"*64+"  ./system.site.yml"
        calls = ["db\t0"] + [json.dumps(site), inventory, inventory]*2
        with patch.object(capture, "identity"), patch.object(capture, "run", side_effect=calls), \
                patch.object(capture.subprocess, "run") as command, \
                patch.object(Path, "read_bytes", return_value=lock):
            capture.capture(self.args)
            self.assertEqual(command.call_args_list[0].args[0][1], "import-db")
            self.assertEqual([c.args[0] for c in command.call_args_list[1:]],
                             [["ddev", "drush", step, "--yes"] for step in self.args.step] * 2)
            self.assertIn("--no-drop", command.call_args_list[0].args[0])
        for n in [1,2]:
            row = json.loads((self.args.inventory / f"base{n}.json").read_text())
            self.assertEqual(row["attempt"], n)
            self.assertEqual(row["steps"], self.args.step)
            self.assertEqual(row["before"], row["after"])
        with self.assertRaisesRegex(ValueError, "fresh inventory"):
            capture.capture(self.args)
