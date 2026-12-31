// What the page asks you to look at, in order: can I trust it, what needs me, where does work sit.
// Pure functions, so node can test them without a page.
import { unitState } from "./path.js";

export const STALE_LIMIT = 180; // seconds; above the server's 60-second refresh

const stepOf = (steps, u) => steps?.[u.loop]?.[u.step];
const heldSince = (u) => Math.min(...(u.holds || []).map((x) => Date.parse(x.time)).filter(Number.isFinite), Date.parse(u.active || u.since) || Infinity);

/** The red header chip: null when nothing is held; names the unit when there is one. */
export function heldChip(units) {
  const held = units.filter((u) => u.held);
  if (!held.length) return null;
  const only = held.length === 1 ? " · " + (held[0].key || held[0].title || held[0].unit) : "";
  return { count: held.length, text: `${held.length} held${only}` };
}

/** Counts for one ring's centre and its steps: "16 units · 1 held · 3 idle", and held counts per step. */
export function ringCounts(units, loop, steps, now = Date.now()) {
  const mine = units.filter((u) => u.loop === loop);
  const held = mine.filter((u) => u.held).length;
  const idle = mine.filter((u) => !u.held && unitState(u, stepOf(steps, u), now).kind === "idle").length;
  const perStep = (steps?.[loop] || []).map((_, i) => ({
    total: mine.filter((u) => u.step === i).length, held: mine.filter((u) => u.step === i && u.held).length }));
  const parts = [mine.length === 1 ? "1 unit" : `${mine.length} units`];
  if (held) parts.push(`${held} held`);
  if (idle) parts.push(`${idle} idle`);
  return { text: parts.join(" · "), held, idle, perStep };
}

/** How much work each project has in the loops: open units (merged ones left), split by loop, with held and
 *  idle counts. Counts every unit, so a hidden project still says what it hides. */
export function projectCounts(units, slugs, steps, now = Date.now()) {
  const out = new Map(slugs.map((s) => [s, { total: 0, inner: 0, outer: 0, held: 0, idle: 0 }]));
  for (const u of units) {
    const c = out.get(u.project);
    if (!c) continue;
    const kind = unitState(u, stepOf(steps, u), now).kind;
    if (kind === "merged") continue;
    c.total++;
    c[u.loop === "outer" ? "outer" : "inner"]++;
    if (kind === "held") c.held++;
    else if (kind === "idle") c.idle++;
  }
  for (const c of out.values()) {
    const parts = [`${c.inner} in the inner loop`, `${c.outer} in the outer loop`];
    if (c.held) parts.push(`${c.held} held`);
    if (c.idle) parts.push(`${c.idle} idle`);
    c.text = c.total ? parts.join(" · ") : "nothing in the loops";
  }
  return out;
}

/** The sidebar: held units oldest first, then idle ones, then outer-loop findings: your decisions first.
 *  Everything else is one count, "N active, nothing needed". */
export function attentionQueue(units, steps, now = Date.now()) {
  const held = [], idle = [], waiting = [];
  let active = 0;
  for (const u of units) {
    const kind = unitState(u, stepOf(steps, u), now).kind;
    if (kind === "merged") continue;
    if (kind === "held") held.push(u);
    else if (kind === "idle") idle.push(u);
    else if (u.need) waiting.push(u);
    else active++;
  }
  held.sort((a, b) => heldSince(a) - heldSince(b));
  const quiet = (u) => Date.parse(u.active || u.since) || 0;
  idle.sort((a, b) => quiet(a) - quiet(b));
  waiting.sort((a, b) => (b.need === "decide") - (a.need === "decide") || quiet(a) - quiet(b));
  return { rows: [...held.map((u) => ({ why: "held", u })), ...idle.map((u) => ({ why: "idle", u })),
                  ...waiting.map((u) => ({ why: "waiting", u }))], active };
}

/** What an outer-loop finding waits for, in words. `since` is how long, already worded. */
export function needNote(u, since) {
  if (u.need === "decide") return `Ticket draft waiting for your yes or no · ${since}`;
  if (u.need === "draft") return `Needs a ticket draft · ${since}`;
  return "Signal waiting for diagnosis";
}

/** Units behind a "+N" marker or at one step, held first, so a hidden held unit is one keypress away. */
export function stepList(units, ids) {
  const want = new Set(ids);
  const list = units.filter((u) => want.has(u.unit));
  return [...list.filter((u) => u.held), ...list.filter((u) => !u.held)];
}

/** The trust badge. A raw event never makes stale or failed data fresh: only a new snapshot does. */
export function liveState({ connected, generated, now = Date.now(), failed = [] }) {
  if (!connected) return { kind: "disconnected", text: "Disconnected", trusted: false };
  if (failed.length) return { kind: "failed", text: `Source failed: ${failed.join(", ")}`, trusted: false };
  const age = (now - Date.parse(generated)) / 1000;
  if (!(age <= STALE_LIMIT)) return { kind: "stale", text: "Stale · updated " + (Number.isFinite(age) ? `${Math.round(age / 60)} min ago` : "never"), trusted: false };
  return { kind: "live", text: "Live", trusted: true };
}

/** A detector chip's words: last run and what it found, or why it is red. */
export function detectorChip(d, ago) {
  if (d.failed) return { text: `${d.name} · failed`, bad: true, title: d.error || "the last run failed" };
  if (!d.enabled) return { text: d.name + " · off", bad: false };
  if (!d.ran) return { text: `${d.name} · not run yet`, bad: false };
  return { text: `${d.name} · ${d.found ?? 0} found · ${ago(d.ran)}`, bad: false,
           title: `${d.waiting || 0} waiting in the outer loop` + (d.dismissed ? `, ${d.dismissed} dismissed` : "") };
}

/** The quiet line naming event types no step claims, so nothing disappears silently. */
export function unplacedLine(unplaced) {
  const kinds = Object.entries(unplaced || {}).sort((a, b) => b[1] - a[1]);
  return kinds.length ? "Not on any step: " + kinds.map(([k, n]) => `${k} (${n})`).join(", ") : "";
}

/** The page address fragment for a picked unit, so the address names it. */
export function unitHash(id) {
  return id ? "#unit=" + encodeURIComponent(id) : "";
}

/** The unit a page address names, or null. A broken address picks nothing. */
export function refFromHash(hash) {
  const m = /^#unit=(.+)$/.exec(hash || "");
  if (!m) return null;
  try { return decodeURIComponent(m[1]); } catch { return null; }
}
