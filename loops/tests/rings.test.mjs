import assert from "node:assert/strict";
import test from "node:test";
import { RINGS, placements, sectorRange } from "../dashboard/rings.js";

const steps = { inner: Array.from({ length: 7 }, (_, i) => ({ id: "s" + i })), outer: Array.from({ length: 4 }, (_, i) => ({ id: "o" + i })) };
const crowd = (n, loop, step) => Array.from({ length: n }, (_, i) => ({ unit: `${loop}-${i}`, loop, step, since: new Date(1000 * i).toISOString() }));

for (const [loop, step] of [["inner", 2], ["outer", 1]]) {
  test(`a crowded ${loop} step keeps every dot inside its own sector and counts the rest`, () => {
    const units = crowd(40, loop, step);
    const spots = placements(units, steps);
    const [from, to] = sectorRange(loop, step, steps[loop].length);
    const g = RINGS.find((r) => r.loop === loop);
    for (const spot of [...spots.values(), ...spots.more]) {
      const half = (spot.dot / g.r) * 57.3;
      assert.ok(spot.deg - half > from && spot.deg + half < to, `${spot.deg} outside ${from}..${to}`);
    }
    assert.equal(spots.more.length, 1);
    assert.equal(spots.size + spots.more[0].count, 40);
    assert.deepEqual(spots.more[0].units, units.slice(spots.size).map((u) => u.unit));
  });
}

test("a quiet step has no marker", () => {
  const spots = placements(crowd(3, "inner", 0), steps);
  assert.equal(spots.size, 3);
  assert.equal(spots.more.length, 0);
});

test("a held unit at a full step keeps its dot; newer un-held units go behind the marker", () => {
  const units = crowd(40, "inner", 2);
  units[39].held = true; // the newest, which used to be the first hidden
  const spots = placements(units, steps);
  assert.ok(spots.has(units[39].unit));
  assert.ok(!spots.more[0].units.includes(units[39].unit));
  assert.equal(spots.size + spots.more[0].count, 40);
});
