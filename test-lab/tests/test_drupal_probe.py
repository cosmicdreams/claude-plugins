"""No Drupal installation required. Exercise the probe's evidence boundaries."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import drupal_probe as probe


class ProbeTests(unittest.TestCase):
    def test_updates(self):
        success = "[success] No database updates required."
        probe.check_updates("", success)
        with self.assertRaises(ValueError):
            probe.check_updates("", "")
        with self.assertRaises(probe.Failed):
            probe.check_updates('[{"module":"example"}]', success)

    def test_config(self):
        known = {"existing": "Different"}
        row = {"existing": {"name": "existing", "state":"Different"}}
        probe.check_config(json.dumps(row), known)
        for drift in [{}, {"existing":"Only in DB"}, {"other":"Different"}]:
            with self.assertRaises(probe.Failed):
                probe.check_config(json.dumps(row), drift)

    def test_web_cursor(self):
        old = "0 PHP Fatal error: old"
        anchor = probe.fingerprint(old)
        self.assertEqual(probe.scan([old,"1 OK"], anchor), 1)
        with self.assertRaises(probe.Failed):
            probe.scan([old,"1 Uncaught Exception: new"], anchor)
        for lines in [[], ["1 OK"], [old, old]]:
            with self.assertRaises(ValueError):
                probe.scan(lines, anchor)

    def test_wrong_site(self):
        data = {"raw":{"name":"demo","primary_url":"https://demo.ddev.site",
                       "status":"running","approot":str(Path.cwd())}}
        with patch.object(probe, "ddev", return_value=(json.dumps(data), "")):
            self.assertEqual(probe.project("demo"), "https://demo.ddev.site")
            with self.assertRaises(ValueError):
                probe.project("other")

    def test_known_and_unknown_errors(self):
        known = "a" * 64
        new = "b" * 64
        self.assertEqual(probe.classify(f"latest 21\ntotal 11\n{known} 11", [known], 10), 11)
        with self.assertRaises(probe.Failed):
            probe.classify(f"latest 22\ntotal 12\n{known} 11\n{new} 1", [known], 10)
        with self.assertRaises(ValueError):
            probe.classify("invalid 11", [known], 10)

    def test_incomplete_counts(self):
        known = ["a" * 64]
        self.assertEqual(probe.classify("total 0\nlatest 10", known, 10), 0)
        for raw in ["", "latest 10", "total 0", "latest 11\ntotal 1",
                    "latest 11\ntotal 0\ntotal 0", "latest 9\ntotal 0"]:
            with self.assertRaises(ValueError):
                probe.classify(raw, known, 10)

    def test_watchdog(self):
        with tempfile.TemporaryDirectory() as tmp, \
             patch.object(probe, "high_water", return_value=10), \
             patch.object(probe, "log_lines", return_value=["original"]), \
             patch.object(probe, "ddev", side_effect=[("latest 11\ntotal 1",""),("latest 9\ntotal 0","")]):
            args = probe.argparse.Namespace(action="begin", evidence=Path(tmp), known_error=[])
            probe.observe(args, "local")
            args.action = "end"
            with self.assertRaises(probe.Failed):
                probe.observe(args, "local")
            with self.assertRaises(ValueError):
                probe.observe(args, "local")
