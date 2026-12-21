import assert from "node:assert/strict";
import test from "node:test";
import { findStop, laps } from "../dashboard/path.js";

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
