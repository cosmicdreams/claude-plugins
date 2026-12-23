// Geometry and drawing for the two rings. Same placement rules as the widget, at any size.
const NS = "http://www.w3.org/2000/svg";

// No white: on a dark page white reads as "off".
export const PALETTE = ["#b69cff", "#7ad7a0", "#ff9ec7", "#8fb8ff", "#9be7d8", "#c9e36b", "#ffc7a8"];

export function projectColor(slug) {
  let h = 7;
  for (const ch of slug || "") h = (Math.imul(h, 31) + ch.codePointAt(0)) >>> 0;
  return PALETTE[h % PALETTE.length];
}

// Each ring starts (and ends) where it faces the other, so work changing loops makes a short hop:
// the inner loop at 3 o'clock, the outer loop at 9 o'clock. Steps run clockwise from there.
// The inner ring takes about 60% of the ring area; an empty outer ring shrinks and dims (fitRings).
export const RINGS = [
  { loop: "inner", name: "Inner loop", cx: 320, cy: 262, r: 172, w: 52, start: 90 },
  { loop: "outer", name: "Outer loop", cx: 815, cy: 262, r: 136, w: 42, start: 270 },
];
const OUTER = { busy: { cx: 815, r: 136, w: 42 }, empty: { cx: 860, r: 88, w: 26 } };

/** Size the outer ring by what it holds. Returns true when it is empty (drawn dimmed). */
export function fitRings(svg, outerEmpty) {
  Object.assign(RINGS[1], outerEmpty ? OUTER.empty : OUTER.busy);
  svg?.classList?.toggle("outer-empty", outerEmpty);
  return outerEmpty;
}

const rad = (deg) => ((deg - 90) * Math.PI) / 180;
const at = (g, radius, deg) => [g.cx + radius * Math.cos(rad(deg)), g.cy + radius * Math.sin(rad(deg))];

export function el(name, attrs = {}, parent) {
  const node = document.createElementNS(NS, name);
  for (const [k, v] of Object.entries(attrs)) node.setAttribute(k, String(v));
  if (parent) parent.appendChild(node);
  return node;
}

function sector(g, from, to) {
  const ro = g.r + g.w / 2, ri = g.r - g.w / 2, large = to - from > 180 ? 1 : 0;
  const [x1, y1] = at(g, ro, from), [x2, y2] = at(g, ro, to), [x3, y3] = at(g, ri, to), [x4, y4] = at(g, ri, from);
  return `M${x1} ${y1} A${ro} ${ro} 0 ${large} 1 ${x2} ${y2} L${x3} ${y3} A${ri} ${ri} 0 ${large} 0 ${x4} ${y4} Z`;
}

/** The middle of a step on its ring, in degrees clockwise from the top. */
export function stepAngle(loop, step, count) {
  const g = RINGS.find((r) => r.loop === loop) || RINGS[0];
  const span = 360 / Math.max(count, 1);
  return g.start + step * span + span / 2;
}

/** A point on a ring's centre line. */
export function ringPoint(loop, deg) {
  const g = RINGS.find((r) => r.loop === loop) || RINGS[0];
  return at(g, g.r, deg);
}

/** Draw the rings' fixed parts: segments, step names, counts, centre labels.
 *  `info[loop]` is ringCounts(): the centre text and per-step totals and held counts. A step with units opens
 *  its list through `open(loop, step)`. */
export function drawFrame(svg, steps, info, open) {
  const frame = svg.querySelector("g.frame") || el("g", { class: "frame" }, svg);
  frame.replaceChildren();
  for (const g of RINGS) {
    const list = steps[g.loop] || [];
    const span = 360 / Math.max(list.length, 1);
    list.forEach((step, i) => {
      const { total: n = 0, held = 0 } = info[g.loop]?.perStep?.[i] || {};
      el("path", { d: sector(g, g.start + i * span + 1.6, g.start + (i + 1) * span - 1.6),
                   class: `sector sector-${g.loop}${n ? " busy" : ""}` }, frame);
      const mid = g.start + i * span + span / 2;
      const [lx, ly] = at(g, g.r + g.w / 2 + 22, mid);
      const anchor = Math.abs(lx - g.cx) < 18 ? "middle" : lx > g.cx ? "start" : "end";
      const label = el("text", { x: lx, y: ly, class: "step-label", "text-anchor": anchor,
                                 "dominant-baseline": "middle" }, frame);
      label.textContent = step.name;
      const count = el("tspan", { class: "step-count", dx: 6 }, label);
      // "3", "2 held" when all here are held, or "3 · 1 held".
      count.textContent = n && held !== n ? String(n) + (held ? " ·" : "") : "";
      if (held) el("tspan", { class: "step-held", dx: held === n ? 6 : 4 }, label).textContent = `${held} held`;
      const hint = el("title", {}, label);
      hint.textContent = (step.hover || []).join(" · ") + (n ? ` · ${n} here: press to list them` : "");
      if (n && open) {
        label.setAttribute("tabindex", "0");
        label.setAttribute("role", "button");
        label.setAttribute("aria-label", `${step.name}: ${n} unit${n === 1 ? "" : "s"}${held ? `, ${held} held` : ""}. List them`);
        label.classList.add("openable");
        label.addEventListener("click", (ev) => { ev.stopPropagation(); open(g.loop, i); });
        label.addEventListener("keydown", (ev) => { if (ev.key === "Enter" || ev.key === " ") { ev.preventDefault(); open(g.loop, i); } });
      }
    });
    const name = el("text", { x: g.cx, y: g.cy - 6, class: `ring-name ring-name-${g.loop}`, "text-anchor": "middle" }, frame);
    name.textContent = g.name;
    const sub = el("text", { x: g.cx, y: g.cy + 16, class: "ring-sub", "text-anchor": "middle" }, frame);
    sub.textContent = info[g.loop]?.text || "0 units";
  }
  return frame;
}

/** Where each unit rests: against the end of its step, two lanes, oldest first.
 *  A step holds only as many dots as fit inside it; the rest become one "+N" marker in the last slot (`more`). */
export function placements(units, steps) {
  const out = new Map();
  out.more = [];
  for (const g of RINGS) {
    const n = Math.max((steps[g.loop] || []).length, 1), span = 360 / n;
    const dot = Math.max(7, g.w * 0.17);
    const gap = ((dot * 2.3) / g.r) * 57.3;
    const dotDeg = (dot / g.r) * 57.3;
    const room = Math.max(1, Math.floor((span - 5 - gap * 1.25 - dotDeg) / gap) + 1) * 2;
    const byStep = new Map();
    for (const u of units.filter((u) => u.loop === g.loop)) {
      if (!byStep.has(u.step)) byStep.set(u.step, []);
      byStep.get(u.step).push(u);
    }
    for (const [step, list] of byStep) {
      list.sort((a, b) => (Date.parse(a.since) || 0) - (Date.parse(b.since) || 0));
      const slot = (i) => {
        const lane = i % 2, col = Math.floor(i / 2);
        const deg = g.start + (step + 1) * span - 3 - gap * 0.75 - col * gap - (lane * gap) / 2;
        return { deg, xy: at(g, g.r + (lane ? -g.w / 4.4 : g.w / 4.4), deg) };
      };
      const fits = list.length > room ? room - 1 : list.length;
      // Who goes behind the marker: the newest un-held units first. Held work needs attention, so it keeps its dot.
      const hide = list.length - fits;
      const extra = new Set(hide ? [...list.filter((u) => u.held), ...list.filter((u) => !u.held)].slice(-hide) : []);
      const kept = list.filter((u) => !extra.has(u)), hid = list.filter((u) => extra.has(u));
      kept.forEach((u, i) => {
        const { deg, xy: [x, y] } = slot(i);
        out.set(u.unit, { x, y, dot, deg });
      });
      if (hid.length) {
        const { deg, xy: [x, y] } = slot(fits);
        out.more.push({ loop: g.loop, step, x, y, dot, deg, count: hid.length, units: hid.map((u) => u.unit) });
      }
    }
  }
  return out;
}

/** The angle range a step's sector covers, for checks. */
export function sectorRange(loop, step, count) {
  const g = RINGS.find((r) => r.loop === loop);
  const span = 360 / Math.max(count, 1);
  return [g.start + step * span, g.start + (step + 1) * span];
}
