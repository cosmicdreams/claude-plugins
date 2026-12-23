"""The widget's Recent, checked by compiling its model with a fixture (needs swiftc, which Xcode provides)."""
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
MODEL = HERE.parent / "macwidget/Widget/Model.swift"


@unittest.skipUnless(shutil.which("swiftc"), "needs swiftc")
class WidgetFeed(unittest.TestCase):
    def test_recent_keeps_every_step_type_and_unit_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            shutil.copyfile(MODEL, Path(tmp) / "Model.swift")
            shutil.copyfile(HERE / "widget_feed_check.swift", Path(tmp) / "main.swift")
            subprocess.run(["swiftc", "-O", "-o", str(Path(tmp) / "check"), str(Path(tmp) / "Model.swift"),
                            str(Path(tmp) / "main.swift")], check=True, capture_output=True, timeout=300)
            out = subprocess.run([str(Path(tmp) / "check")], capture_output=True, text=True, check=True).stdout
        self.assertEqual(out.strip(), "signal.diagnosed,unit.closed")


if __name__ == "__main__":
    unittest.main()
