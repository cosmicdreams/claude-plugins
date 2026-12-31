import assert from "node:assert/strict";
import test from "node:test";
import { findStop, laps, replayFrames } from "../dashboard/path.js";

const e = (id, loop, step) => ({ id, loop, step });

test("a picked stop stays on its events when an older event adds a stop before it", () => {
  const before = laps([e("a", "inner", 0), e("b", "inner", 2)]);
  assert.deepEqual(findStop(before, "b"), { lap: 0, stop: 1 });
  const after = laps([e("z", "outer", 1), e("a", "inner", 0), e("b", "inner", 2)]);
  assert.deepEqual(findStop(after, "b"), { lap: 1, stop: 1 });
  assert.equal(after[1].stops[1].events[0].id, "b");
});

test("a stop that is gone is not picked", () => {
  assert.equal(findStop(laps([e("a", "inner", 0)]), "gone"), null);
  assert.equal(findStop([], null), null);
});

test("replay has a frame per event, so a recovery at one step is not one stop", () => {
  const frames = replayFrames([e("a", "inner", 2), { ...e("b", "inner", 2), held: true }, e("c", "inner", 2), e("d", "inner", 3)]);
  assert.deepEqual(frames.map((f) => [f.event.id, f.stop, f.moved]), [["a", 0, true], ["b", 0, false], ["c", 0, false], ["d", 1, true]]);
});

import { historyMissing, stopOutcome, unitState } from "../dashboard/path.js";

const NOW = Date.parse("2030-01-01T12:00:00Z");
const ago = (s) => new Date(NOW - s * 1000).toISOString();

test("each state has its own label", () => {
  assert.equal(unitState({ last: "pr.merged", held: false }, {}, NOW).label, "Merged");
  assert.equal(unitState({ held: true, holds: [{ reason: "proof" }, { reason: "review" }] }, {}, NOW).label, "Held: proof, review");
  assert.equal(unitState({ loop: "outer", active: ago(10) }, {}, NOW).label, "Waiting in outer loop");
  assert.equal(unitState({ loop: "inner", active: ago(60) }, { stale_after: 600 }, NOW).label, "Active");
  assert.deepEqual(unitState({ loop: "inner", active: ago(7200) }, { stale_after: 600 }, NOW), { kind: "idle", label: "Idle 2 h" });
  assert.equal(unitState({ loop: "inner", active: ago(1800) }, {}, NOW).kind, "active");
});

test("a unit whose first kept event is past pick-up says its history is missing", () => {
  assert.equal(historyMissing({ dropped: 0, history: [{ type: "review.updated" }] }), true);
  assert.equal(historyMissing({ dropped: 0, history: [{ type: "unit.picked" }] }), false);
  assert.equal(historyMissing({ dropped: 3, history: [{ type: "review.updated" }] }), false);
});

test("a stop that recovered is retried, not held", () => {
  assert.equal(stopOutcome({ events: [{ held: true }, { held: false }] }), "retried");
  assert.equal(stopOutcome({ events: [{ held: false }, { type: "pr.refused" }] }), "held");
  assert.equal(stopOutcome({ events: [{ held: false }] }), "clear");
  assert.equal(stopOutcome({ events: [{ held: true }, { held: false, stale: true }] }), "held");
});
