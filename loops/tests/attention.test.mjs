import assert from "node:assert/strict";
import test from "node:test";
import { attentionQueue, heldChip, liveState, needNote, projectCounts, refFromHash, ringCounts, stepList, unitHash } from "../dashboard/attention.js";

const NOW = Date.parse("2030-01-01T12:00:00Z");
const ago = (s) => new Date(NOW - s * 1000).toISOString();
const STEPS = { inner: [{ stale_after: 600 }, { stale_after: 600 }], outer: [{ stale_after: 600 }] };
const unit = (id, extra = {}) => ({ unit: id, key: id, loop: "inner", step: 0, active: ago(10), since: ago(10), ...extra });

test("one held and three idle units: header, ring centre and step counts", () => {
  const units = [unit("ACME-42", { held: true, holds: [{ reason: "proof", time: ago(50) }], step: 1 }),
                 unit("ACME-1", { active: ago(7200) }), unit("ACME-2", { active: ago(7200) }), unit("ACME-3", { active: ago(7200) }),
                 unit("ACME-4")];
  assert.deepEqual(heldChip(units), { count: 1, text: "1 held · ACME-42" });
  const ring = ringCounts(units, "inner", STEPS, NOW);
  assert.equal(ring.text, "5 units · 1 held · 3 idle");
  assert.deepEqual(ring.perStep, [{ total: 4, held: 0 }, { total: 1, held: 1 }]);
  assert.equal(heldChip([unit("x")]), null);
  assert.equal(heldChip([unit("a", { held: true }), unit("b", { held: true })]).text, "2 held");
});

test("a held unit older than 25 newer passing units is the only row", () => {
  const units = [unit("ACME-42", { held: true, holds: [{ reason: "proof", time: ago(5000) }], active: ago(500) }),
                 ...Array.from({ length: 25 }, (_, i) => unit("ACME-" + (100 + i), { active: ago(i) }))];
  const q = attentionQueue(units, STEPS, NOW);
  assert.deepEqual(q.rows.map((r) => r.u.unit), ["ACME-42"]);
  assert.equal(q.active, 25);
});

test("held oldest first, then idle, then outer signals waiting", () => {
  const units = [unit("new-held", { held: true, holds: [{ time: ago(100) }] }),
                 unit("idle", { active: ago(9000) }),
                 unit("old-held", { held: true, holds: [{ time: ago(900) }] }),
                 unit("signal", { loop: "outer", step: 0, need: "diagnose", active: ago(900) }),
                 unit("bare", { loop: "outer", step: 0, need: "draft", active: ago(800) }),
                 unit("yours", { loop: "outer", step: 1, need: "decide" }),
                 unit("filed", { loop: "outer", step: 2, need: null }),
                 unit("merged", { last: "pr.merged" })];
  assert.deepEqual(attentionQueue(units, STEPS, NOW).rows.map((r) => [r.why, r.u.unit]),
                   [["held", "old-held"], ["held", "new-held"], ["idle", "idle"],
                    ["waiting", "yours"], ["waiting", "signal"], ["waiting", "bare"]]);
});

test("a finding says whether it waits for your answer, a draft or a diagnosis", () => {
  assert.deepEqual(["decide", "draft", "diagnose"].map((need) => needNote({ need }, "2 d ago")),
                   ["Ticket draft waiting for your yes or no · 2 d ago", "Needs a ticket draft · 2 d ago", "Signal waiting for diagnosis"]);
});

test("every unit behind a +N marker is listed, held first", () => {
  const units = [unit("a"), unit("b", { held: true }), unit("c"), unit("d")];
  assert.deepEqual(stepList(units, ["a", "b", "c"]).map((u) => u.unit), ["b", "a", "c"]);
});

test("trust: stale past the limit, disconnected, failed source", () => {
  assert.equal(liveState({ connected: true, generated: ago(30), now: NOW }).kind, "live");
  assert.equal(liveState({ connected: true, generated: ago(400), now: NOW }).kind, "stale");
  assert.equal(liveState({ connected: false, generated: ago(5), now: NOW }).kind, "disconnected");
  assert.equal(liveState({ connected: true, generated: ago(5), now: NOW, failed: ["Slack"] }).kind, "failed");
  assert.equal(liveState({ connected: true, generated: ago(5), now: NOW }).trusted, true);
});

import { detectorChip, unplacedLine } from "../dashboard/attention.js";

test("a detector chip says 0 found, failed, or off", () => {
  const ago = () => "3 min ago";
  assert.equal(detectorChip({ name: "Slack", enabled: true, ran: "t", found: 0 }, ago).text, "Slack · 0 found · 3 min ago");
  assert.deepEqual(detectorChip({ name: "Slack", enabled: true, ran: "t", found: 0, failed: true, error: "gh exit 1" }, ago),
                   { text: "Slack · failed", bad: true, title: "gh exit 1" });
  assert.equal(detectorChip({ name: "Slack", enabled: false }, ago).text, "Slack · off");
});

test("unplaced event types are named on a quiet line", () => {
  assert.equal(unplacedLine({ "weird.thing": 2, "odd.one": 5 }), "Not on any step: odd.one (5), weird.thing (2)");
  assert.equal(unplacedLine({}), "");
});

test("the page address names the picked unit and finds it again", () => {
  assert.equal(unitHash("pncb:fix/glossary-nullable"), "#unit=pncb%3Afix%2Fglossary-nullable");
  assert.equal(unitHash(null), "");
  assert.equal(refFromHash("#unit=pncb%3Afix%2Fglossary-nullable"), "pncb:fix/glossary-nullable");
  assert.equal(refFromHash(""), null);
  assert.equal(refFromHash("#other=1"), null);
  assert.equal(refFromHash("#unit=%E0%A4%A"), null); // a broken address picks nothing rather than throwing
});

test("work per project: open units by loop, held and idle, merged left out, hidden projects still counted", () => {
  const units = [unit("ACME-1", { project: "acme" }), unit("ACME-2", { project: "acme", held: true, holds: [{ reason: "proof", time: ago(60) }] }),
                 unit("ACME-3", { project: "acme", active: ago(7200) }), unit("ACME-4", { project: "acme", last: "pr.merged" }),
                 unit("sig-1", { project: "acme", loop: "outer" }), unit("EX-1", { project: "example" }), unit("stray", { project: "other" })];
  const c = projectCounts(units, ["acme", "example", "quiet"], STEPS, NOW);
  assert.deepEqual([...c.keys()], ["acme", "example", "quiet"]);
  const { text, ...acme } = c.get("acme");
  assert.deepEqual(acme, { total: 4, inner: 3, outer: 1, held: 1, idle: 1 });
  assert.equal(text, "3 in the inner loop · 1 in the outer loop · 1 held · 1 idle");
  assert.equal(c.get("example").total, 1);
  assert.equal(c.get("quiet").text, "nothing in the loops");
});
