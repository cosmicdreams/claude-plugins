"""Every proof gate case again, with the decision made by the gate service on a real local NATS server."""
import json
import os
from pathlib import Path
import shlex
import shutil
import socket
import subprocess
import sys
import time
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_proof_gate as base  # noqa: E402

NATS = shutil.which("nats") or "/opt/homebrew/bin/nats"
SERVER = shutil.which("nats-server") or "/opt/homebrew/bin/nats-server"
HAVE = Path(NATS).exists() and Path(SERVER).exists()


def free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


@unittest.skipUnless(HAVE, "needs nats-server and nats")
class BusGate(base.Gate):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        port = free_port()
        cls.nats_env = dict(cls.env, NATS_URL="nats://127.0.0.1:%d" % port, NATS_USER="u", NATS_PASSWORD="p")
        cls.nats_env.pop("NATS_CONTEXT", None)
        cls.server = subprocess.Popen([SERVER, "-a", "127.0.0.1", "-p", str(port), "--user", "u", "--pass", "p"],
                                      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        cls.addClassCleanup(cls.server.kill)
        config = cls.home / ".config/loops"
        config.mkdir(parents=True, exist_ok=True)
        (config / "creds.json").write_text(json.dumps({"url": cls.nats_env["NATS_URL"], "user": "u", "password": "p"}))
        cls.decider = [sys.executable, "-I", str(base.PLUGIN / "hooks/proof_gate.py"), "--serve"]
        (config / "loops.json").write_text(json.dumps({"gate": {"mode": "bus", "decider": cls.decider}}))
        cls.start_service()

    @classmethod
    def start_service(cls):
        cls.service = None
        deadline = time.monotonic() + 60
        while time.monotonic() < deadline:
            if cls.service is None or cls.service.poll() is not None:  # it exits when the server is not listening yet
                cls.service = subprocess.Popen([NATS, "reply", "loops.gate.>", "--command", shlex.join(cls.decider)],
                                               env=cls.nats_env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                cls.addClassCleanup(cls.service.kill)
            probe = subprocess.run([NATS, "request", "--raw", "--timeout", "1s", "loops.gate.probe.pr.requested",
                                    json.dumps({"event": {"tool_name": "Read", "tool_input": {}, "cwd": "/"}})],
                                   env=cls.nats_env, capture_output=True, text=True)
            if probe.stdout.strip().startswith("{"):
                return
            time.sleep(0.1)
        raise RuntimeError("gate service did not start")

    def test_bus_mode_is_in_use(self):
        out = subprocess.run([NATS, "request", "--raw", "--timeout", "8s", "loops.gate.site.pr.requested",
                              json.dumps({"event": {"tool_name": "Bash", "tool_input": {"command": base.COMMAND},
                                                    "cwd": str(self.tree)}, "env": {"GH_HOST": "github.com"}})],
                             env=self.nats_env, capture_output=True, text=True).stdout
        self.assertEqual(json.loads(out), {"allow": True, "reason": ""})

    def test_stopped_service_refuses_and_ordinary_commands_pass(self):
        self.service.kill()
        self.service.wait()
        try:
            self.invoke(2)
            self.assertEqual(subprocess.run(self.command, input=json.dumps(
                {"tool_name": "Bash", "tool_input": {"command": "ls"}, "cwd": str(self.tree)}),
                env=self.env, text=True, capture_output=True, timeout=40).returncode, 0)
        finally:
            type(self).start_service()


if __name__ == "__main__":
    unittest.main()
