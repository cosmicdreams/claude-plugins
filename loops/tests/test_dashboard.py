import http.client
import json
import socket
import sys
import tempfile
import threading
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import loops  # noqa: E402

TOKEN = "test-token-123"
STATE = {"units": [], "steps": {"inner": [], "outer": []}, "projects": [], "latest": [], "recent": [], "detectors": []}


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class DashboardTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.saved = loops.WIDGET_SETTINGS
        loops.WIDGET_SETTINGS = Path(self.tmp.name) / "widget.json"
        self.port = free_port()
        self.hub = loops.Hub(lambda: dict(STATE))
        self.server = loops.make_dashboard(self.hub, TOKEN, loops.PLUGIN / "dashboard", self.port)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        loops.WIDGET_SETTINGS = self.saved
        self.tmp.cleanup()

    def call(self, method, path, headers=None, body=None, host=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        sent = {"Host": host or "127.0.0.1:%d" % self.port}
        sent.update(headers or {})
        conn.request(method, path, body=body, headers=sent)
        res = conn.getresponse()
        return res, res.read()

    def cookie(self):
        return {"Cookie": "loops_dash=" + TOKEN}

    def test_listens_on_loopback_only(self):
        self.assertEqual(self.server.server_address[0], "127.0.0.1")

    def test_nothing_without_the_token(self):
        for path in ("/", "/api/status", "/api/events", "/app.js"):
            res, _ = self.call("GET", path)
            self.assertEqual(res.status, 401, path)
        res, _ = self.call("GET", "/?t=wrong")
        self.assertEqual(res.status, 403)

    def test_token_link_sets_a_strict_http_only_cookie(self):
        res, _ = self.call("GET", "/?t=" + TOKEN)
        self.assertEqual(res.status, 303)
        cookie = res.getheader("Set-Cookie")
        self.assertIn("HttpOnly", cookie)
        self.assertIn("SameSite=Strict", cookie)

    def test_signed_in_page_and_data_carry_the_security_headers(self):
        res, body = self.call("GET", "/", self.cookie())
        self.assertEqual(res.status, 200)
        self.assertIn(b"<svg id=\"rings\"", body)
        self.assertIn("default-src 'self'", res.getheader("Content-Security-Policy"))
        self.assertEqual(res.getheader("X-Content-Type-Options"), "nosniff")
        res, body = self.call("GET", "/api/status", self.cookie())
        self.assertEqual(json.loads(body)["units"], [])
        res, _ = self.call("GET", "/../scripts/loops.py", self.cookie())
        self.assertEqual(res.status, 404)

    def test_other_host_names_are_refused(self):
        res, _ = self.call("GET", "/api/status", self.cookie(), host="evil.example:%d" % self.port)
        self.assertEqual(res.status, 403)

    def test_settings_need_origin_and_are_cleaned(self):
        body = json.dumps({"names": {"acme": "ACME\x07 site", "bad": 5}, "watch": ["acme", 3],
                           "jira_base": "https://example.atlassian.net/jira/software/projects", "extra": "x"})
        json_type = {"Content-Type": "application/json"}
        res, _ = self.call("POST", "/api/settings", dict(self.cookie(), **json_type), body)
        self.assertEqual(res.status, 403)  # no Origin
        res, _ = self.call("POST", "/api/settings", dict(self.cookie(), Origin="http://evil.example", **json_type), body)
        self.assertEqual(res.status, 403)
        res, _ = self.call("POST", "/api/settings", dict(Origin="http://127.0.0.1:%d" % self.port, **json_type), body)
        self.assertEqual(res.status, 401)  # no cookie
        res, out = self.call("POST", "/api/settings",
                             dict(self.cookie(), Origin="http://127.0.0.1:%d" % self.port, **json_type), body)
        self.assertEqual(res.status, 200)
        saved = json.loads(loops.WIDGET_SETTINGS.read_text())
        self.assertEqual(saved, {"names": {"acme": "ACME  site"}, "watch": ["acme"],
                                 "jira_base": "https://example.atlassian.net/browse/"})
        self.assertEqual(json.loads(out), saved)

    def test_events_stream_starts_with_state_then_passes_events_on(self):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        conn.request("GET", "/api/events", headers=dict(self.cookie(), Host="127.0.0.1:%d" % self.port))
        res = conn.getresponse()
        self.assertEqual(res.getheader("Content-Type"), "text/event-stream")
        self.assertEqual(res.fp.readline().strip(), b"event: state")
        res.fp.readline()
        res.fp.readline()
        self.hub.send("evt", {"type": "unit.picked"})
        self.assertEqual(res.fp.readline().strip(), b"event: evt")
        self.assertIn(b"unit.picked", res.fp.readline())
        conn.close()


if __name__ == "__main__":
    unittest.main()


class PageScriptTests(unittest.TestCase):
    def test_path_helpers_pass_their_node_tests(self):
        import shutil
        import subprocess
        node = shutil.which("node") or "/opt/homebrew/bin/node"
        here = Path(__file__).resolve().parent
        run = subprocess.run([node, "--test", *sorted(str(p) for p in here.glob("*.test.mjs"))],
                             capture_output=True, text=True, timeout=60)
        self.assertEqual(run.returncode, 0, run.stdout[-2000:] + run.stderr[-2000:])

    def test_every_page_module_is_served(self):
        served = {name for name, _ in loops.DASH_FILES.values()}
        for module in (loops.PLUGIN / "dashboard").glob("*.js"):
            self.assertIn(module.name, served)
