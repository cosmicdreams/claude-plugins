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
