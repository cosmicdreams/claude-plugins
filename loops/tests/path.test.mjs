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
