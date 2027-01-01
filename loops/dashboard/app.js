// Loops dashboard: a read-only view of the inner and outer loops. Plain modules, no libraries.
// All text from events goes in with textContent, never as HTML.
import { RINGS, drawFrame, el, fitRings, placements, projectColor, ringPoint, stepAngle } from "./rings.js";
import { attentionQueue, detectorChip, heldChip, liveState, projectCounts, refFromHash, ringCounts, stepList, unitHash, unplacedLine } from "./attention.js";
import { findStop, historyMissing, laps, replayFrames, stopOutcome, unitState } from "./path.js";

const $ = (id) => document.getElementById(id);
const svg = $("rings");
const atoms = new Map();
const ISSUE_KEYS = "Enter opens the issue. Space selects the item.";
const HIDDEN_KEY = "loops.hidden";
const FILTER_KEY = "loops.filter"; // projects the list is narrowed to; the rings ignore it
let state = null;
let picked = refFromHash(location.hash); // the address names the picked unit, so it can be shared
let pendingPick = null; // let a double-click finish before selecting moves its target
let pickedStop = null; // the id of an event in the picked stop, so new events cannot move the pick
let replay = null;  // the running replay, if any
let playing = null; // the stop the replay is at: { lap, stop }
let hidden = new Set(JSON.parse(localStorage.getItem(HIDDEN_KEY) || "[]"));
let filtered = JSON.parse(localStorage.getItem(FILTER_KEY) || "[]");
let listing = history.state?.listing ?? null;  // a step's units shown in the sidebar: { title, ids }
let connected = false;
let shownFor = null; // the unit whose path was last scrolled to its current stop

// ---------- small helpers ----------

function h(tag, props = {}, ...kids) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(props)) {
    if (k === "class") node.className = v;
    else if (k === "text") node.textContent = v;
    else if (k.startsWith("on")) node.addEventListener(k.slice(2), v);
    else node.setAttribute(k, v);
  }
  for (const kid of kids) if (kid != null) node.append(kid);
  return node;
}

function ago(time) {
  if (!time) return "";
  const s = (Date.now() - Date.parse(time)) / 1000;
  if (s < 90) return "just now";
  if (s < 5400) return `${Math.round(s / 60)} min ago`;
  if (s < 129600) return `${Math.round(s / 3600)} h ago`;
  return `${Math.round(s / 86400)} d ago`;
}

const safeUrl = (u) => (typeof u === "string" && u.startsWith("https://") ? u : null);

function describe(e) {
  const d = e.detail || "";
  switch (e.type) {
    case "unit.picked": return "picked up";
    case "quick.checked": return "quick checks " + (d || "ran");
    case "proof.finished": return "ready proof " + (d || "finished");
    case "pr.requested": return "asked to open a pull request";
    case "pr.allowed": return "PR gate allowed it";
    case "pr.refused": return "PR gate refused" + (d ? ": " + d : "");
    case "pr.opened": return "pull request opened";
    case "review.updated": return "review: " + (d || "updated");
    case "checks.updated": return "checks: " + (d || "updated");
    case "pr.merged": return "merged";
    case "ticket.changed": return "ticket: " + (d || "changed");
    case "ticket.commented": return d || "someone commented";
    case "ticket.assigned": return d || "assigned to you";
    case "unit.closed": return "closed without merging";
    case "signal.received": return "signal" + (d ? ": " + d : "");
    case "signal.diagnosed": return "diagnosed" + (d ? ": " + d : "");
    case "unit.linked": return "linked to " + (e.tracker ? `a ${e.tracker} ticket` : "a ticket");
    case "unit.prioritized": return "prioritized" + (d ? ": " + d : "");
    case "process.linted": return "process lint " + (d || "ran");
    case "file.edited": return "edited" + (d ? ": " + d : "");
    case "ticket.created": return (e.tracker ? e.tracker + " ticket" : "ticket") + " created";
    default: return e.type;
  }
}

const projectOf = (slug) => state.projects.find((p) => p.slug === slug);
const nameOf = (slug) => state.settings?.names?.[slug] || projectOf(slug)?.name || slug || "";
const usesJira = (slug) => Boolean(projectOf(slug)?.jira);

function issueUrl(u) {
  const recorded = safeUrl(u.issue_url);
  if (recorded) return recorded;
  const key = u.key || "";
  const github = /^([\w-]+)?#(\d+)$/.exec(key);
  if (github) {
    const repo = projectOf(github[1] || u.project)?.repo;
    return /^[\w.-]+\/[\w.-]+$/.test(repo || "") ? `https://github.com/${repo}/issues/${github[2]}` : null;
  }
  const base = safeUrl(state.settings?.jira_base);
  return /^[A-Z]/.test(key) && base ? base + encodeURIComponent(key) : null;
}

function keyLabel(u, link = false) {
  const url = link && issueUrl(u);
  if (url) return h("a", { class: "key", href: url, target: "_blank", rel: "noopener noreferrer", text: u.key || "Issue" });
  return u.key ? h("span", { class: "key", text: u.key }) : h("span", { class: "nokey", text: "No issue" });
}

function openIssue(id) {
  const u = state.units.find((x) => x.unit === id);
  const url = u && issueUrl(u);
  if (!url) return false;
  window.open(url, "_blank", "noopener,noreferrer");
  return true;
}

// ---------- what is shown ----------

function shownProjects() {
  const watch = state.settings?.watch || [];
  if (watch.length) return state.projects.filter((p) => watch.includes(p.slug));
  return state.projects.filter((p) => p.inner || state.units.some((u) => u.project === p.slug));
}

function visibleUnits() {
  const shown = new Set(shownProjects().map((p) => p.slug));
  return state.units.filter((u) => shown.has(u.project) && !hidden.has(u.project));
}

// ---------- drawing ----------

function render() {
  if (!state) return;
  if (picked && !state.units.some((u) => u.unit === picked) && !state.error) {
    picked = null;
    pickedStop = null;
    history.replaceState(history.state, "", location.pathname + location.search);
  }
  const units = visibleUnits();
  const info = {};
  for (const g of RINGS) info[g.loop] = ringCounts(units, g.loop, state.steps);
  fitRings(svg, info.outer.perStep.every((s) => !s.total));
  drawFrame(svg, state.steps, info, openStep);
  drawAtoms(units);
  drawPills();
  drawHeld(units);
  drawDetails();
  drawJourney();
  drawDetectors();
  drawQueue(units);
  drawLive();
  document.body.classList.toggle("picked", Boolean(picked));
}

function drawAtoms(units) {
  let layer = svg.querySelector("g.atoms");
  if (!layer) layer = el("g", { class: "atoms" }, svg);
  svg.appendChild(layer); // keep dots above the frame
  if (replay) svg.appendChild(replay.ghost); // and the replay dot above them
  const spots = placements(units, state.steps);
  const keep = new Set();
  for (const u of units) {
    const spot = spots.get(u.unit);
    if (!spot) continue;
    keep.add(u.unit);
    let g = atoms.get(u.unit);
    if (!g) {
      g = el("g", { class: "atom fresh", tabindex: 0, role: "button" });
      g.style.transform = `translate(${spot.x}px, ${spot.y}px)`; // placed before it is shown, so it fades in where it rests
      el("circle", { class: "halo" }, g);
      el("circle", { class: "core" }, g);
      el("circle", { class: "picked" }, g);
      el("circle", { class: "nokey" }, g);
      g.addEventListener("click", (ev) => { ev.stopPropagation(); clickUnit(ev, g.dataset.unit); });
      g.addEventListener("dblclick", () => doubleClickUnit(g.dataset.unit));
      g.addEventListener("keydown", (ev) => {
        if (ev.key === "Enter" || ev.key === " ") {
          ev.preventDefault();
          if (ev.key !== "Enter" || !openIssue(g.dataset.unit)) pick(g.dataset.unit);
        }
      });
      g.addEventListener("pointerenter", (ev) => showTip(g.dataset.unit, ev));
      g.addEventListener("pointermove", (ev) => moveTip(ev));
      g.addEventListener("pointerleave", hideTip);
      g.addEventListener("focus", () => showTip(g.dataset.unit, null, g));
      g.addEventListener("blur", hideTip);
      atoms.set(u.unit, g);
      layer.appendChild(g);
    }
    g.dataset.unit = u.unit;
    g.classList.remove("gone");
    g.classList.toggle("held", Boolean(u.held));
    g.classList.toggle("idle", unitState(u, state.steps[u.loop]?.[u.step]).kind === "idle");
    g.setAttribute("aria-label", `${u.key || nameOf(u.project)}: ${u.title || u.unit}`);
    g.setAttribute("aria-description", issueUrl(u) ? ISSUE_KEYS : "");
    const color = projectColor(u.project);
    const [halo, core, ring, mark] = g.children;
    halo.setAttribute("r", spot.dot * 1.9);
    halo.setAttribute("fill", color);
    core.setAttribute("r", spot.dot);
    core.setAttribute("fill", color);
    ring.setAttribute("r", spot.dot + 5);
    ring.setAttribute("visibility", picked === u.unit ? "visible" : "hidden");
    const noKey = !u.key && usesJira(u.project);
    mark.setAttribute("r", noKey ? 3.2 : 0);
    mark.setAttribute("cx", spot.dot * 0.8);
    mark.setAttribute("cy", -spot.dot * 0.8);
    g.style.transform = `translate(${spot.x}px, ${spot.y}px)`; // moves glide (CSS transition)
  }
  for (const [id, g] of atoms) {
    if (!keep.has(id) && !g.classList.contains("gone")) {
      g.classList.add("gone");
      setTimeout(() => { if (g.classList.contains("gone")) { g.remove(); atoms.delete(id); } }, 500);
    }
  }
  // A full step: the dots that did not fit are one "+N" marker in its last slot, never spilled into the next step.
  let more = svg.querySelector("g.more");
  if (!more) more = el("g", { class: "more" }, svg);
  svg.appendChild(more);
  more.replaceChildren();
  for (const m of spots.more) {
    const g = el("g", { class: "more-mark", transform: `translate(${m.x} ${m.y})`, tabindex: 0, role: "button",
                        "aria-label": `${m.count} more at ${stepName(m.loop, m.step)}: list them` }, more);
    const open = () => openStep(m.loop, m.step, m.units);
    g.addEventListener("click", (ev) => { ev.stopPropagation(); open(); });
    g.addEventListener("keydown", (ev) => { if (ev.key === "Enter" || ev.key === " ") { ev.preventDefault(); open(); } });
    el("circle", { r: m.dot * 1.35 }, g);
    el("text", { "text-anchor": "middle", "dominant-baseline": "central" }, g).textContent = `+${m.count}`;
    const names = m.units.map((id) => state.units.find((u) => u.unit === id)).map((u) => u?.key || u?.title || "").filter(Boolean);
    el("title", {}, g).textContent = `${m.count} more at ${stepName(m.loop, m.step)}: ${names.slice(0, 12).join(", ")}${names.length > 12 ? " …" : ""}`;
  }
}

function drawPills() {
  const box = $("pills");
  box.replaceChildren();
  const list = shownProjects();
  box.hidden = list.length < 2; // one project needs no switch
  const counts = projectCounts(state.units, list.map((p) => p.slug), state.steps);
  for (const p of list) {
    const off = hidden.has(p.slug);
    const c = counts.get(p.slug);
    const pill = h("button", { type: "button", class: `pill${p.inner ? "" : " out"}${off ? " hidden" : ""}`,
                               "aria-pressed": String(!off),
                               title: `${nameOf(p.slug)}: ${c.text}. Click to ${off ? "show" : "hide"}.` +
                                      (p.inner ? "" : " Not enrolled in the inner loop.") });
    const dot = h("span", { class: "dot" });
    dot.style.background = p.inner ? projectColor(p.slug) : "var(--off)";
    pill.append(dot, document.createTextNode(nameOf(p.slug)), h("span", { class: "count", text: String(c.total) }));
    if (c.held) pill.append(h("span", { class: "count held", text: `${c.held} held` }));
    pill.addEventListener("click", () => {
      off ? hidden.delete(p.slug) : hidden.add(p.slug);
      localStorage.setItem(HIDDEN_KEY, JSON.stringify([...hidden]));
      render();
    });
    box.append(pill);
  }
}

function stepName(loop, step) {
  return state.steps[loop]?.[step]?.name || "";
}

function statusClass(text) {
  if (/pass|allowed/i.test(text)) return "status-pass";
  if (/fail|refused/i.test(text)) return "status-fail";
  return "status-other";
}

function drawDetails() {
  const panel = $("details");
  const u = picked && state.units.find((x) => x.unit === picked);
  if (!u) { panel.hidden = true; return; }
  panel.hidden = false;
  const body = $("details-body");
  body.replaceChildren();
  if (u.next) {
    const link = safeUrl(u.next.link);
    body.append(h("div", { class: "next" }, h("p", { class: "next-text", text: u.next.text }),
      link ? h("a", { class: "next-link", href: link, target: "_blank", rel: "noopener noreferrer", text: "Open the pull request or ticket" }) : null,
      u.next.command ? h("code", { class: "next-command", text: u.next.command }) : null));
  }
  const head = h("div", {}, keyLabel(u, true));
  body.append(head, h("h3", { class: "title", text: u.title || u.unit }),
    h("p", { class: "ref" }, h("span", { text: "Reference " }), h("code", { text: u.unit, title: "Paste this to name the unit in a conversation" })));

  const facts = h("dl", { class: "facts" });
  const fact = (label, value) => { if (value) facts.append(h("dt", { text: label }), h("dd", {}, value)); };
  fact("Project", nameOf(u.project) + (projectOf(u.project)?.inner ? " · inner loop" : ""));
  fact("Step", `${u.loop === "inner" ? "Inner" : "Outer"} · ${stepName(u.loop, u.step)}`);
  fact("At this step since", ago(u.since));
  if (u.active && u.active !== u.since) fact("Last activity", ago(u.active));
  const pr = u.refs?.pr;
  const prUrl = safeUrl(u.refs?.url);
  if (pr) fact("Pull request", prUrl ? h("a", { href: prUrl, target: "_blank", rel: "noopener noreferrer", text: "#" + pr }) : "#" + pr);
  const now = unitState(u, state.steps[u.loop]?.[u.step]);
  fact("State", h("span", { class: { held: "status-fail", idle: "status-other", merged: "status-pass" }[now.kind] || "", text: now.label }));
  for (const hold of u.holds || []) fact("Held by " + hold.reason, hold.detail || "—");
  fact("Ticket status", u.ticket?.status);
  fact("Assignee", u.ticket?.assignee);
  body.append(facts);
  const facts2 = h("dl", { class: "facts" });
  const more = (label, value) => { if (value) facts2.append(h("dt", { text: label }), h("dd", {}, value)); };
  more("Branch", u.refs?.branch && (u.attempt > 1 ? `${u.refs.branch} · attempt ${u.attempt}` : u.refs.branch));
  if (u.head?.sha) more("Commit", u.head.sha.slice(0, 8) + " · seen " + ago(u.head.observed_at));
  if (u.proof) more("Ready proof", h("span", { class: u.proof.current === false ? "status-other" : statusClass(u.proof.status),
    text: `${u.proof.status || "finished"} · ${ago(u.proof.time)}` + (u.proof.current === false ? " · for an earlier commit" : "") }));
  if (u.gate) more("PR gate", h("span", { class: u.gate.superseded ? "status-other" : u.gate.allowed ? "status-pass" : "status-fail",
    text: (u.gate.allowed ? "allowed" : "refused" + (u.gate.detail ? ": " + u.gate.detail : "")) + " · " + ago(u.gate.time) +
          (u.gate.superseded ? " · superseded by a newer commit" : "") }));
  if (facts2.children.length) body.append(h("details", { class: "evidence" }, h("summary", { text: "Branch and evidence" }), facts2));
}

// ---------- path: the picked unit's loops laid flat ----------

const clock = (t) => t ? new Date(t).toLocaleString([], { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" }) : "";

function span(from, to) {
  const s = (Date.parse(to) - Date.parse(from)) / 1000;
  if (!(s >= 0)) return "";
  if (s < 90) return "under 2 min";
  if (s < 5400) return `${Math.round(s / 60)} min`;
  if (s < 129600) return `${Math.round(s / 3600)} h`;
  return `${Math.round(s / 86400)} d`;
}

function station(kind, loop, step, extra = {}) {
  const name = stepName(loop, step);
  const box = h("div", { class: `station ${kind}` });
  const head = extra.onclick ? h("button", { class: "station-head", type: "button" }) : h("div", { class: "station-head" });
  head.append(h("span", { class: "node" }), h("span", { class: "station-label" }, h("span", { class: "station-name", text: name })));
  if (extra.onclick) {
    head.addEventListener("click", extra.onclick);
    head.setAttribute("aria-pressed", String(Boolean(extra.on)));
    head.title = "Details for " + name;
  } else {
    const why = { ahead: ["Not reached yet", "not reached"], unknown: ["Before the history Loops has", "unknown"] }[kind]
      || ["No event recorded for this step on this pass", "no event recorded"];
    head.title = why[0];
    // Say why the station is empty: not reached yet, before known history, or passed with nothing recorded.
    head.querySelector(".station-label").append(h("span", { class: "station-why", text: why[1] }));
  }
  box.append(head);
  return box;
}

function drawJourney() {
  const section = $("journey");
  const u = picked && state.units.find((x) => x.unit === picked);
  if (!u || !u.history?.length) { section.hidden = true; stopReplay(); return; }
  section.hidden = false;
  $("journey-title").textContent = "Path · " + (u.key ? u.key + " · " : "") + (u.title || u.unit);
  const box = $("laps");
  box.replaceChildren();
  const all = laps(u.history);
  const seen = {};
  if (u.dropped) box.append(h("p", { class: "history-cut", role: "note",
    text: `History starts part-way: ${u.dropped} earlier event${u.dropped === 1 ? " was" : "s were"} not kept, so this path and its replay begin later than the work did.` }));
  const missing = historyMissing(u);
  if (missing) box.append(h("p", { class: "history-cut", role: "note",
    text: "Earlier history unavailable: the first event Loops has for this work is past pick-up." }));
  const at = findStop(all, pickedStop);
  if (!at) pickedStop = null;
  all.forEach((lap, li) => {
    seen[lap.loop] = (seen[lap.loop] || 0) + 1;
    const count = (state.steps[lap.loop] || []).length;
    const last = li === all.length - 1;
    const row = h("div", { class: `lap lap-${lap.loop}` });
    row.append(h("div", { class: "lap-name" },
      h("span", { text: lap.loop === "inner" ? "Inner loop" : "Outer loop" }),
      h("span", { class: "hint", text: (seen[lap.loop] > 1 ? `pass ${seen[lap.loop]} · ` : "") + clock(lap.stops[0].events[0].time) })));
    const track = h("div", { class: "track" });
    let prev = -1;
    lap.stops.forEach((stop, si) => {
      if (stop.step > prev + 1 && !(si === 0 && li > 0)) {
        // Before the first kept event nothing is known, so those stations never claim "no event recorded".
        const before = missing && li === 0 && si === 0;
        for (let s = prev + 1; s < stop.step; s++) track.append(station(before ? "unknown" : "dim", lap.loop, s));
      }
      const here = last && si === lap.stops.length - 1;
      const on = at?.lap === li && at?.stop === si;
      const outcome = stopOutcome(stop);
      const held = outcome === "held" && (here ? u.held || stop.events.at(-1).type === "pr.refused" : true);
      const kind = ["done", here ? "here" : "", held ? "held" : "", si > 0 && stop.step <= prev ? "back" : "", on ? "on" : ""].filter(Boolean).join(" ");
      const st = station(kind + (playing?.lap === li && playing?.stop === si ? " playing" : ""), lap.loop, stop.step, { on, onclick: () => {
        pickedStop = on ? null : stop.events[0].id;
        drawJourney();
      } });
      if (si > 0 && stop.step <= prev) st.querySelector(".station-label").append(h("span", { class: "tag", text: "back" }));
      if (here) st.querySelector(".station-label").append(h("span", { class: "tag now", text: "here now" }));
      if (outcome === "retried") st.querySelector(".station-label").append(h("span", { class: "tag", text: "retried" }));
      const list = h("ol", { class: "notes" });
      const shown = stop.events.slice(-4);
      if (stop.events.length > shown.length) list.append(h("li", { class: "hint", text: `+${stop.events.length - shown.length} earlier` }));
      for (const e of shown) {
        const li2 = h("li", { class: e.held || e.type === "pr.refused" || /fail/i.test(e.detail || "") ? "bad" : "" },
          h("span", { text: describe(e) }), h("span", { class: "when", text: clock(e.time) }));
        list.append(li2);
      }
      st.append(list);
      st.dataset.lap = li;
      st.dataset.stop = si;
      track.append(st);
      prev = stop.step;
    });
    if (last) for (let s = prev + 1; s < count; s++) track.append(station("ahead", lap.loop, s));
    row.append(track);
    box.append(row);
  });
  drawStopMeta(u, all, at);
  // On a new pick, bring the "here now" stop into its track's view. Only the track scrolls, never the page.
  if (shownFor !== u.unit && !replay) {
    shownFor = u.unit;
    const here = box.querySelector(".lap:last-child .station.here");
    if (here) here.parentElement.scrollLeft = here.offsetLeft - here.parentElement.clientWidth / 2 + here.offsetWidth / 2;
  }
}

function drawStopMeta(u, all, at) {
  const meta = $("stop-meta");
  const lap = at && all[at.lap];
  const stop = lap?.stops[at.stop];
  if (!stop) { meta.hidden = true; return; }
  meta.hidden = false;
  meta.replaceChildren();
  const info = state.steps[lap.loop]?.[stop.step] || {};
  const next = lap.stops[at.stop + 1] || all[at.lap + 1]?.stops[0];
  const entered = stop.events[0].time;
  const left = next ? next.events[0].time : null;
  meta.append(h("div", { class: "panel-head" },
    h("h3", { text: `${info.name || "Step"} · ${lap.loop === "inner" ? "Inner" : "Outer"} loop` }),
    h("button", { class: "icon small", type: "button", "aria-label": "Close step details", text: "×",
                  onclick: () => { pickedStop = null; drawJourney(); } })));
  const facts = h("dl", { class: "facts" });
  const fact = (label, value) => { if (value) facts.append(h("dt", { text: label }), h("dd", {}, value)); };
  fact("What runs here", (info.hover || []).join(" · "));
  fact("Entered", clock(entered));
  fact(left ? "Left" : "Still here", left ? `${clock(left)} · after ${span(entered, left)}` : `for ${span(entered, new Date().toISOString())}`);
  fact("Events", String(stop.events.length));
  meta.append(facts);
  const table = h("table", { class: "events" });
  table.append(h("thead", {}, h("tr", {}, ...["When", "What happened", "Detail", "From"].map((t) => h("th", { text: t })))));
  const tbody = h("tbody");
  for (const e of [...stop.events].reverse()) {
    const detail = h("td", {});
    if (e.detail) detail.append(h("span", { class: statusClass(e.detail), text: e.detail }));
    const link = safeUrl(e.url);
    if (link) detail.append(document.createTextNode(" "), h("a", { href: link, target: "_blank", rel: "noopener noreferrer", text: "open" }));
    if (e.ref) detail.append(h("div", { class: "ref", text: e.ref }));
    const ran = [e.file, e.checks?.length ? e.checks.join(", ") : "", e.seconds != null ? e.seconds + " s" : ""].filter(Boolean);
    if (ran.length) detail.append(h("div", { class: "ref", text: ran.join(" · ") }));
    if (e.sha) detail.append(h("div", { class: "ref", text: "commit " + String(e.sha).slice(0, 8) + (e.stale ? " · earlier commit, history only" : "") }));
    tbody.append(h("tr", { class: e.held || e.type === "pr.refused" ? "bad" : "" },
      h("td", { class: "when", text: clock(e.time) }), h("td", { text: describe(e) + (e.held ? " · held" : "") }),
      detail, h("td", { class: "hint", text: e.source || "" })));
  }
  table.append(tbody);
  meta.append(table);
}

function drawDetectors() {
  const row = $("detectors");
  row.replaceChildren();
  for (const d of state.detectors || []) {
    const chip = detectorChip(d, ago);
    row.append(h("span", { class: `chip detector${d.enabled ? "" : " off"}${chip.bad ? " failed" : ""}`, title: chip.title || "" },
      h("span", { class: "dot" }), document.createTextNode(chip.text)));
  }
  const line = unplacedLine(state.unplaced);
  $("unplaced").textContent = line;
  $("unplaced").hidden = !line;
}

// ---------- attention: held chip, queue, trust ----------

function drawHeld(units) {
  const chip = $("held-chip");
  const held = heldChip(units);
  chip.hidden = !held;
  if (!held) return;
  chip.textContent = held.text;
  const first = units.find((u) => u.held);
  chip.title = held.count === 1 ? "Open " + (first.key || first.title || first.unit) : "Show held units in the sidebar";
  chip.onclick = () => {
    if (held.count === 1) return pick(first.unit);
    $("queue-loops").open = true;
    $("queue-panel").querySelector(".unit-row.held")?.focus();
  };
}

function unitRow(u, note) {
  const dot = h("span", { class: "dot" });
  dot.style.background = projectColor(u.project);
  const key = keyLabel(u);
  const row = h("button", { type: "button", class: "unit-row" + (u.held ? " held" : "") }, dot,
    h("span", { class: "row-body" }, h("span", { class: "row-top" }, key, document.createTextNode(" "), h("span", { class: "title", text: u.title || u.unit })),
      h("span", { class: "row-why", text: note })));
  if (issueUrl(u)) row.setAttribute("aria-description", ISSUE_KEYS);
  row.addEventListener("click", (ev) => clickUnit(ev, u.unit));
  row.addEventListener("dblclick", () => doubleClickUnit(u.unit));
  row.addEventListener("keydown", (ev) => {
    if (ev.key === "Enter" && openIssue(u.unit)) ev.preventDefault();
  });
  return h("li", {}, row);
}

function openStep(loop, step, ids) {
  const units = visibleUnits();
  listing = { title: `${stepName(loop, step)} · ${loop === "inner" ? "Inner" : "Outer"} loop`,
              ids: ids || units.filter((u) => u.loop === loop && u.step === step).map((u) => u.unit) };
  pushView();
  drawQueue(units);
  $("queue").querySelector("button")?.focus();
}

$("queue-back").addEventListener("click", () => {
  listing = null;
  pushView();
  drawQueue(visibleUnits());
});

function drawQueue(units) {
  const list = $("queue"), rest = $("queue-rest"), others = $("queue-loops"), filter = $("queue-filter");
  list.replaceChildren();
  filter.replaceChildren();
  $("queue-loops-list").replaceChildren();
  $("queue-back").hidden = !listing;
  if (listing) {
    $("queue-title").textContent = listing.title;
    for (const u of stepList(units, listing.ids)) {
      const at = unitState(u, state.steps[u.loop]?.[u.step]);
      list.append(unitRow(u, at.label + " · here " + ago(u.since)));
    }
    rest.textContent = "";
    filter.hidden = others.hidden = true;
    return;
  }
  $("queue-title").textContent = "Needs you";
  const q = attentionQueue(units, filtered);
  filter.hidden = q.chips.length < 2;
  for (const { slug, count } of q.chips) {
    const on = q.on.includes(slug);
    const chip = h("button", { type: "button", class: "pill", "aria-pressed": String(on), "data-slug": slug,
                               title: on ? `Stop narrowing the list to ${nameOf(slug)}` : `Narrow the list to ${nameOf(slug)}` });
    const dot = h("span", { class: "dot" });
    dot.style.background = projectColor(slug);
    chip.append(dot, document.createTextNode(nameOf(slug)), h("span", { class: "count", text: String(count) }));
    chip.addEventListener("click", () => {
      filtered = on ? filtered.filter((s) => s !== slug) : [...filtered, slug];
      localStorage.setItem(FILTER_KEY, JSON.stringify(filtered));
      drawQueue(visibleUnits());
      $("queue-filter").querySelector(`[data-slug="${CSS.escape(slug)}"]`)?.focus();
    });
    filter.append(chip);
  }
  for (const u of q.mine) list.append(unitRow(u, `${u.next.text} · ${ago(u.since)}`));
  for (const u of q.rest) {
    $("queue-loops-list").append(unitRow(u, `${stepName(u.loop, u.step)} · ${u.next.text}`));
  }
  others.hidden = !q.rest.length;
  $("queue-loops-title").textContent = `Loops has these (${q.rest.length})`;
  rest.textContent = q.mine.length ? "" : "Nothing needs you.";
}

function drawLive() {
  if (!state) return;
  const failed = (state.sources || []).filter((s) => s.failed).map((s) => s.name);
  const now = state.error ? { kind: "failed", text: "Loops data unavailable: " + state.error, trusted: false }
    : liveState({ connected, generated: state.generated, failed });
  const live = $("live");
  live.className = "live " + now.kind;
  $("live-text").textContent = now.text;
  live.title = now.trusted ? "Updated " + new Date(state.generated).toLocaleTimeString() : "The counts below may be wrong";
  $("queue-panel").classList.toggle("dimmed", !now.trusted);
  $("queue-note").hidden = now.trusted;
}

// ---------- hover and selection ----------

const tip = $("tip");

function showTip(id, ev, anchor) {
  const u = state.units.find((x) => x.unit === id);
  if (!u) return;
  tip.replaceChildren(h("strong", { text: (u.key ? u.key + " · " : "") + (u.title || u.unit) }),
                      h("span", { class: "hint", text: `${nameOf(u.project)} · ${stepName(u.loop, u.step)}${u.held ? " · held" : ""}` }));
  tip.hidden = false;
  if (ev) moveTip(ev);
  else if (anchor) {
    const r = anchor.getBoundingClientRect(), s = tip.parentElement.getBoundingClientRect();
    tip.style.left = `${r.right - s.left + 8}px`;
    tip.style.top = `${r.top - s.top}px`;
  }
}

function moveTip(ev) {
  const s = tip.parentElement.getBoundingClientRect();
  tip.style.left = `${ev.clientX - s.left + 14}px`;
  tip.style.top = `${ev.clientY - s.top + 10}px`;
}

function hideTip() { tip.hidden = true; }

function pushView() {
  cancelPendingPick();
  history.pushState({ listing }, "", location.pathname + location.search + unitHash(picked));
}

function cancelPendingPick() {
  clearTimeout(pendingPick?.timer);
  pendingPick = null;
}

function clickUnit(ev, id) {
  if (pendingPick && pendingPick.id !== id) pick(pendingPick.id);
  if (!ev.detail || !state.units.some((u) => u.unit === id && issueUrl(u))) {
    pick(id);
  } else if (ev.detail === 1 && picked !== id) {
    cancelPendingPick();
    pendingPick = { id, timer: setTimeout(() => pick(id), 500) };
  }
}

function doubleClickUnit(id) {
  if (openIssue(id)) pick(id);
}

function pick(id) {
  cancelPendingPick();
  if (picked === id || (id && !state.units.some((u) => u.unit === id))) return;
  stopReplay();
  picked = id;
  pickedStop = null;
  pushView();
  render();
}

svg.addEventListener("click", () => pick(null));
addEventListener("popstate", () => {
  cancelPendingPick();
  stopReplay();
  picked = refFromHash(location.hash);
  pickedStop = null;
  listing = history.state?.listing ?? null;
  render();
});
$("close-details").addEventListener("click", () => pick(null));

// ---------- replay: the picked unit's dot travels its history again ----------

const still = matchMedia("(prefers-reduced-motion: reduce)");
const sleep = (ms) => new Promise((done) => setTimeout(done, ms));
const ease = (t) => (t < 0.5 ? 2 * t * t : 1 - (-2 * t + 2) ** 2 / 2);

function tween(ms, frame) {
  if (still.matches || ms <= 0) { frame(1); return Promise.resolve(); }
  return new Promise((done) => {
    const start = performance.now();
    const tick = (now) => {
      if (!replay) return done();
      const t = Math.min(1, (now - start) / ms);
      frame(ease(t));
      t < 1 ? requestAnimationFrame(tick) : done();
    };
    requestAnimationFrame(tick);
  });
}

function showPlaying(stop) {
  playing = stop;
  for (const node of document.querySelectorAll("#laps .station.playing")) node.classList.remove("playing");
  if (!stop) return;
  const node = document.querySelector(`#laps .station[data-lap="${stop.lap}"][data-stop="${stop.stop}"]`);
  if (!node) return;
  node.classList.add("playing");
  const track = node.parentElement;
  track.scrollTo({ left: node.offsetLeft - track.clientWidth / 2 + node.offsetWidth / 2, behavior: still.matches ? "auto" : "smooth" });
}

/** Move the dot from one stop to the next: along the ring, or a hop across to the other ring. */
function travel(ghost, from, to) {
  const place = ([x, y]) => ghost.setAttribute("transform", `translate(${x} ${y})`);
  const count = (loop) => (state.steps[loop] || []).length;
  const a = stepAngle(to.loop, to.step, count(to.loop));
  if (!from) { place(ringPoint(to.loop, a)); return tween(500, (t) => ghost.setAttribute("opacity", t)); }
  if (from.loop === to.loop) {
    const b = stepAngle(from.loop, from.step, count(from.loop));
    const turn = a - b; // forward goes clockwise, back goes the other way
    return tween(Math.min(1600, 260 * Math.abs(to.step - from.step) + 200), (t) => place(ringPoint(to.loop, b + turn * t)));
  }
  const [x1, y1] = ringPoint(from.loop, stepAngle(from.loop, from.step, count(from.loop)));
  const [x2, y2] = ringPoint(to.loop, a);
  return tween(1300, (t) => place([x1 + (x2 - x1) * t, y1 + (y2 - y1) * t - 45 * Math.sin(Math.PI * t)]));
}

/** The caption under the path: which event this is, what it said, and how long after the one before. */
function caption(frames, k) {
  const box = $("replay-caption");
  if (k == null) { box.hidden = true; box.textContent = ""; return; }
  const f = frames[k], prev = frames[k - 1];
  const bad = f.event.held || f.event.type === "pr.refused" || /fail/i.test(f.event.detail || "");
  box.hidden = false;
  box.className = "replay-caption" + (bad ? " bad" : "");
  box.textContent = [`${k + 1} of ${frames.length}`, stepName(f.loop, f.step), describe(f.event), clock(f.event.time),
                     prev ? "+" + (span(prev.event.time, f.event.time) || "0 min") : ""].filter(Boolean).join(" · ");
}

/** Show frame k at once (stepping while paused): the dot jumps, the station lights, the caption updates. */
function showFrame(k) {
  const r = replay;
  const f = r.frames[k];
  const count = (state.steps[f.loop] || []).length;
  r.ghost.setAttribute("transform", `translate(${ringPoint(f.loop, stepAngle(f.loop, f.step, count)).join(" ")})`);
  r.ghost.setAttribute("opacity", 1);
  r.ghost.classList.toggle("bad", Boolean(f.event.held || f.event.type === "pr.refused" || /fail/i.test(f.event.detail || "")));
  r.at = k;
  showPlaying(f);
  caption(r.frames, k);
}

/** Wait between frames; a pause holds here until resumed, and stepping moves the frame meanwhile. */
async function hold(run, ms) {
  await sleep(ms);
  while (replay === run && run.paused) await new Promise((wake) => { run.wake = wake; });
}

async function playPath() {
  const u = picked && state.units.find((x) => x.unit === picked);
  if (!u) return;
  stopReplay();
  const frames = replayFrames(u.history);
  if (!frames.length) return;
  const color = projectColor(u.project);
  const ghost = el("g", { class: "ghost", opacity: 0 });
  el("circle", { r: 16, fill: color, opacity: 0.3 }, ghost);
  el("circle", { class: "ghost-core", r: 9, fill: color, stroke: "#fff", "stroke-width": 2 }, ghost);
  svg.appendChild(ghost);
  const run = replay = { ghost, frames, at: -1, paused: false, wake: null };
  svg.classList.add("replaying");
  setReplayButton(true);
  while (replay === run && run.at < frames.length - 1) {
    const k = run.at + 1, f = frames[k], from = run.at >= 0 ? frames[run.at] : null;
    if (f.moved) await travel(ghost, from, f); // only a change of step moves the dot; more events at one step do not
    if (replay !== run) return;
    showFrame(k);
    await hold(run, still.matches ? 1100 : f.moved ? 700 : 900);
  }
  await hold(run, 1200);
  if (replay === run) stopReplay();
}

function stopReplay() {
  if (!replay) return;
  const run = replay;
  replay = null;
  run.ghost.remove();
  if (run.wake) run.wake();
  svg.classList.remove("replaying");
  showPlaying(null);
  caption(null);
  setReplayButton(false);
}

function setReplayButton(on) {
  const button = $("replay");
  button.textContent = on ? "■ Stop" : "▶ Replay";
  button.setAttribute("aria-pressed", String(on));
  for (const id of ["replay-pause", "replay-back", "replay-next"]) $(id).hidden = !on;
  setPauseButton();
}

function setPauseButton() {
  const paused = Boolean(replay?.paused);
  $("replay-pause").textContent = paused ? "▶ Resume" : "❚❚ Pause";
  $("replay-pause").setAttribute("aria-pressed", String(paused));
  $("replay-back").disabled = !paused || !(replay?.at > 0);
  $("replay-next").disabled = !paused || !(replay && replay.at < replay.frames.length - 1);
}

$("replay").addEventListener("click", () => (replay ? stopReplay() : playPath()));
$("replay-pause").addEventListener("click", () => {
  if (!replay) return;
  replay.paused = !replay.paused;
  if (!replay.paused && replay.wake) replay.wake();
  setPauseButton();
});
$("replay-back").addEventListener("click", () => { if (replay?.paused && replay.at > 0) { showFrame(replay.at - 1); setPauseButton(); } });
$("replay-next").addEventListener("click", () => {
  if (replay?.paused && replay.at < replay.frames.length - 1) { showFrame(replay.at + 1); setPauseButton(); }
});

// ---------- settings (display only) ----------

const dialog = $("settings");

$("open-settings").addEventListener("click", () => {
  if (!state) return;
  const box = $("settings-projects");
  box.replaceChildren();
  const watch = new Set(state.settings?.watch || []);
  for (const p of state.projects) {
    const check = h("input", { type: "checkbox", "data-slug": p.slug, "aria-label": "Show " + p.slug });
    check.checked = watch.has(p.slug);
    const name = h("input", { type: "text", "data-name": p.slug, placeholder: p.name, "aria-label": "Name for " + p.slug });
    name.value = state.settings?.names?.[p.slug] || "";
    box.append(h("div", { class: "setting-row" }, check, h("span", { class: "slug", text: p.slug }), name));
  }
  $("settings-jira").value = state.settings?.jira_base || "";
  $("settings-error").hidden = true;
  dialog.showModal();
});

$("settings-cancel").addEventListener("click", () => dialog.close());

$("settings-form").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  const names = {}, watch = [];
  for (const input of dialog.querySelectorAll("input[data-name]")) if (input.value.trim()) names[input.dataset.name] = input.value.trim();
  for (const input of dialog.querySelectorAll("input[data-slug]")) if (input.checked) watch.push(input.dataset.slug);
  const jira = $("settings-jira").value.trim();
  const error = $("settings-error");
  if (jira && !jira.startsWith("https://")) { error.textContent = "The Jira link must start with https://"; error.hidden = false; return; }
  try {
    const res = await fetch("/api/settings", { method: "POST", headers: { "Content-Type": "application/json" },
                                               body: JSON.stringify({ names, watch, jira_base: jira }) });
    if (!res.ok) throw new Error((await res.json()).error || res.statusText);
    state.settings = await res.json();
    dialog.close();
    render();
  } catch (err) {
    error.textContent = "Could not save: " + err.message;
    error.hidden = false;
  }
});

// ---------- live connection ----------

// Only a new snapshot makes the badge fresh. A raw event says the server is up; it does not refresh counts.
function connect() {
  const source = new EventSource("/api/events");
  source.addEventListener("open", () => { connected = true; drawLive(); });
  source.addEventListener("state", (ev) => {
    connected = true;
    state = JSON.parse(ev.data);
    render();
  });
  source.addEventListener("error", () => { connected = false; drawLive(); });
}

// Replay keys: Space plays or pauses, arrows step while paused, Esc stops.
document.addEventListener("keydown", (ev) => {
  if (!picked || ev.defaultPrevented || ev.target.closest?.("input, textarea, dialog, button")) return;
  if (ev.key === " ") { ev.preventDefault(); if (!replay) playPath(); else $("replay-pause").click(); }
  else if (ev.key === "ArrowLeft" && replay?.paused) $("replay-back").click();
  else if (ev.key === "ArrowRight" && replay?.paused) $("replay-next").click();
  else if (ev.key === "Escape" && replay) stopReplay();
});

setInterval(() => { if (state) { drawQueue(visibleUnits()); drawDetectors(); drawLive(); } }, 15000); // ages and staleness
connect();
