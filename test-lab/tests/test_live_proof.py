"""A finished proof tells Loops about itself, and a named happening keeps one id."""
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "hooks"))
sys.path.insert(0, str(HERE.parent / "scripts"))
import loops_emit  # noqa: E402
import verify_change  # noqa: E402


class StableIds(unittest.TestCase):
    def test_a_named_happening_keeps_its_id_and_unnamed_ones_do_not_collide(self):
        with mock.patch.object(loops_emit.dt, "datetime", wraps=loops_emit.dt.datetime) as clock:
            clock.now.return_value = loops_emit.dt.datetime(2030, 1, 1, tzinfo=loops_emit.dt.timezone.utc)
            a = loops_emit.event("proof.finished", "/w/acme", "feature/a", {}, "x", ident="receipt|r1")
            plain = loops_emit.event("proof.finished", "/w/acme", "feature/a", {}, "x")
            clock.now.return_value = loops_emit.dt.datetime(2030, 1, 2, tzinfo=loops_emit.dt.timezone.utc)
            b = loops_emit.event("proof.finished", "/w/acme", "feature/a", {}, "y", ident="receipt|r1")
            later = loops_emit.event("proof.finished", "/w/acme", "feature/a", {}, "x")
        self.assertEqual(a["id"], b["id"])
        self.assertNotEqual(plain["id"], later["id"])


class LiveProof(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.TemporaryDirectory()
        self.addCleanup(self.home.cleanup)
        policy = Path(self.home.name) / ".config/test-lab"
        policy.mkdir(parents=True)
        (policy / "projects.json").write_text(json.dumps({
            "/w/acme": {"repo": "example/acme",
                        "branches": {"feature/a": {"tree": "/elsewhere/acme-a", "base": "main"}}}}))
        patcher = mock.patch.dict(os.environ, {"HOME": self.home.name})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.sent = []
        emit = mock.patch.object(loops_emit, "emit", side_effect=lambda *a: self.sent.append(a))
        emit.start()
        self.addCleanup(emit.stop)

    def test_a_finished_proof_is_published_with_its_receipt_sha_and_read_time(self):
        state = {"root": "/elsewhere/acme-a", "head": "abc123"}
        proof = {"status": "FAIL", "reason": "unit failed", "branch": "feature/a"}
        verify_change.publish_live("/elsewhere/acme-a", state, proof, Path("/runs/r1"), "2030-01-01T00:00:00Z")
        self.assertEqual(len(self.sent), 1)
        etype, workspace, branch, data, source = self.sent[0]
        self.assertEqual((etype, workspace, branch), ("proof.finished", "/w/acme", "feature/a"))
        self.assertEqual(data["receipt"], "r1")
        self.assertEqual(data["sha"], "abc123")
        self.assertTrue(data["live"] and data["held"])
        self.assertEqual(data["observed_at"], "2030-01-01T00:00:00Z")

    def test_a_checkout_under_the_workspace_maps_to_it(self):
        self.assertEqual(verify_change.workspace_for("/w/acme/worktrees/x"), "/w/acme")
        self.assertIsNone(verify_change.workspace_for("/w/acmeother/x"))

    def test_health_runs_and_unknown_checkouts_publish_nothing(self):
        proof = {"status": "PASS", "branch": "feature/a"}
        verify_change.publish_live("/elsewhere/acme-a", {"all": True}, proof, Path("/runs/r2"), "t")
        verify_change.publish_live("/nowhere", {"head": "x"}, proof, Path("/runs/r3"), "t")
        self.assertEqual(self.sent, [])


if __name__ == "__main__":
    unittest.main()
