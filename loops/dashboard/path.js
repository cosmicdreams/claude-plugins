// Pure helpers for the path view, kept apart from the page so they can be tested with node.

/** Split history into laps (a new lap each time the work changes loop) and stops (runs of one step). */
export function laps(history) {
  const out = [];
  for (const e of history || []) {
    let lap = out[out.length - 1];
    if (!lap || lap.loop !== e.loop) out.push(lap = { loop: e.loop, stops: [] });
    let stop = lap.stops[lap.stops.length - 1];
    if (!stop || stop.step !== e.step) lap.stops.push(stop = { step: e.step, events: [] });
    stop.events.push(e);
  }
  return out;
}

/** Where the stop holding event `id` is now. Positions shift when older events arrive; the event does not. */
export function findStop(all, id) {
  if (!id) return null;
  for (let lap = 0; lap < all.length; lap++) {
    const stop = all[lap].stops.findIndex((s) => s.events.some((e) => e.id === id));
    if (stop >= 0) return { lap, stop };
  }
  return null;
}

/** Replay frames: one per event, in order, so a fail and then a pass at one step are two frames.
 *  `moved` says the dot must travel to reach this frame's stop. */
export function replayFrames(history) {
  const frames = [];
  laps(history).forEach((lap, li) => lap.stops.forEach((stop, si) => stop.events.forEach((event, ei) =>
    frames.push({ lap: li, stop: si, loop: lap.loop, step: stop.step, event, moved: ei === 0 }))));
  return frames;
}

const ENTRY = new Set(["unit.picked", "signal.received"]);
const DEFAULT_STALE = 3600; // seconds without activity before a unit counts as idle, when its step names none

function age(seconds) {
  if (seconds < 90) return "under 2 min";
  if (seconds < 5400) return `${Math.round(seconds / 60)} min`;
  if (seconds < 129600) return `${Math.round(seconds / 3600)} h`;
  return `${Math.round(seconds / 86400)} d`;
}

/** What a unit is doing, in words: Merged, Held (with reasons), Waiting in outer loop, Idle (with age) or Active.
 *  `step` is the unit's step from the steps config; its stale_after (seconds) decides when activity is old. */
export function unitState(u, step, now = Date.now()) {
  if (u.last === "pr.merged") return { kind: "merged", label: "Merged" };
  if (u.held) {
    const reasons = (u.holds || []).map((x) => x.reason);
    return { kind: "held", label: "Held" + (reasons.length ? ": " + reasons.join(", ") : u.detail ? ": " + u.detail : "") };
  }
  if (u.loop === "outer") return { kind: "waiting", label: "Waiting in outer loop" };
  const quiet = (now - Date.parse(u.active || u.since)) / 1000;
  const limit = step?.stale_after ?? DEFAULT_STALE;
  if (quiet > limit) return { kind: "idle", label: `Idle ${age(quiet)}` };
  return { kind: "active", label: "Active" };
}

/** True when the kept history starts after the work did, with no trim to explain it (the importer can start a
 *  unit from any event). The path then says "earlier history unavailable", never "no event recorded". */
export function historyMissing(u) {
  const first = (u.history || [])[0];
  return Boolean(first) && !u.dropped && !ENTRY.has(first.type);
}

/** A stop that held and then recovered reads "retried", not a permanent failure. */
export function stopOutcome(stop) {
  const bad = (e) => e.held || e.type === "pr.refused";
  const events = (stop.events || []).filter((e) => !e.stale);
  if (!events.some(bad)) return "clear";
  return bad(events.at(-1)) ? "held" : "retried";
}
