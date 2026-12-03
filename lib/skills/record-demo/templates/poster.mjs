// Poster templates for slides.mjs. Each takes its own block in beats.json "poster":
//   cards    (default) title, up to 3 chips and 1-2 screenshot cards. For tours and several results.
//   number   one measured result as the headline, and a card that adds a second fact.
//   compare  the same item in two views (same time, or two real states), ringed in both.
//   release  product name, version and the features in the order the video shows them.
//   zoom     one element on a familiar page, enlarged from a dimmed view of the page.
// Only release may go without a screenshot. Rules that make each one honest are checked here.
import fs from 'node:fs';
import { here, config, W, H, brand, esc, img } from './demo.mjs';

const HI = brand.highlight || '#f5c542', GOOD = brand.good || '#7ee2a8';
const TEMPLATES = ['release', 'number', 'zoom', 'compare'];
const CLIPS = config.beats.filter((b) => b.kind === 'clip').map((b) => b.id);

// --- shots ---------------------------------------------------------------------------------
const shot = (name) => {
  const png = `${here}shots/${name}.png`, meta = `${here}shots/${name}.json`;
  if (!fs.existsSync(png)) throw new Error(`shots/${name}.png is missing (run node shots.mjs)`);
  return { png, ...(fs.existsSync(meta) ? JSON.parse(fs.readFileSync(meta, 'utf8')) : { scale: 1, boxes: {}, texts: [] }) };
};
const boxOf = (s, name, what) => {
  const b = s.boxes?.[name];
  if (!b) throw new Error(`${what}: box "${name}" was not recorded; add it to the shot's "boxes" and rerun shots.mjs`);
  return b;
};
const inside = (b, c) => b[0] >= c[0] - 1 && b[1] >= c[1] - 1 && b[0] + b[2] <= c[0] + c[2] + 1 && b[1] + b[3] <= c[1] + c[3] + 1;
const overlaps = (a, b) => a[0] < b[0] + b[2] && b[0] < a[0] + a[2] && a[1] < b[1] + b[3] && b[1] < a[1] + a[3];
const textIn = (s, crop) => s.texts.filter((x) => overlaps(x.b, crop)).map((x) => x.t).join(' ');
const numbers = (t) => (String(t).match(/\d[\d,.]*%?/g) || []).map((n) => n.replace(/[.,]$/, ''));
// Move a crop's top and bottom edges so no line of text is cut in half.
const snapLines = (s, [x, y, w, h]) => {
  let top = y, bottom = y + h;
  for (const { b } of s.texts) {
    if (b[0] + b[2] < x || b[0] > x + w) continue;
    if (b[1] < top && b[1] + b[3] > top) top = b[1] - 4;
    if (b[1] < bottom && b[1] + b[3] > bottom) bottom = b[1] - 2;
  }
  return [x, Math.max(0, top), w, bottom - Math.max(0, top)];
};
// Shrink a block's box to the text it holds, so a ring hugs the words rather than the full-width block.
const hug = (s, b) => {
  const t = s.texts.filter((x) => inside(x.b, b)).map((x) => x.b);
  if (!t.length) return b;
  const x0 = Math.min(...t.map((r) => r[0])), y0 = Math.min(...t.map((r) => r[1]));
  return [x0, y0, Math.max(...t.map((r) => r[0] + r[2])) - x0, Math.max(...t.map((r) => r[1] + r[3])) - y0];
};
// Ring padding never reaches past half the gap to the nearest line above or below.
const ringPad = (s, b, max = 10) => {
  let pad = max;
  for (const { b: o } of s.texts) {
    if (overlaps(o, b) || o[0] + o[2] < b[0] || o[0] > b[0] + b[2]) continue;
    const gap = o[1] >= b[1] + b[3] ? o[1] - (b[1] + b[3]) : b[1] - (o[1] + o[3]);
    if (gap >= 0) pad = Math.min(pad, gap / 2);
  }
  return Math.max(2, pad);
};
// A div showing crop [x, y, w, h] (CSS pixels of the shot) at display size dw x dh.
const crop = (s, [x, y, w], dw, dh, extra = '') => {
  const k = dw / w;
  return `<div style="width:${dw}px;height:${dh}px;background:url('${img(s.png)}') no-repeat;
    background-size:${W * k}px auto;background-position:-${x * k}px -${y * k}px;${extra}"></div>`;
};

// --- shared pieces -------------------------------------------------------------------------
const runtime = (r) => (/^\d+:\d\d$/.test(r || '') ? `Walkthrough · ${r}` : `${esc(r || '')} walkthrough`);
const play = (p, pos = 'left:96px;bottom:84px') => `<div class="rt" style="position:absolute;${pos}"><i></i>${runtime(p.runtime)}</div>`;
// data-fit="min px" shrinks text to fit its box; data-lines caps the lines. The kicker, runtime,
// release numerals and text inside screenshots are labels and are exempt from the floors.
const CSS = `.k{color:${HI}}
.rt{display:flex;align-items:center;gap:16px;font-size:34px;font-weight:700}
.rt i{width:68px;height:68px;border-radius:50%;background:#fff;display:grid;place-items:center;flex:none;box-shadow:0 10px 30px rgba(0,0,0,.4)}
.rt i:after{content:"";margin-left:6px;border-left:24px solid ${brand.bg};border-top:15px solid transparent;border-bottom:15px solid transparent}
.card{position:absolute;border-radius:14px;overflow:hidden;box-shadow:0 24px 60px rgba(0,0,0,.5);outline:2px solid rgba(255,255,255,.15)}
.ring{position:absolute;border:5px solid ${HI};border-radius:10px}
.num{flex:none;width:60px;height:60px;border-radius:50%;background:${GOOD};color:${brand.bg};font-weight:900;font-size:32px;display:grid;place-items:center}
[data-fit]{overflow:hidden}`;
export const FIT_JS = `(() => {
  for (const el of document.querySelectorAll('[data-fit]')) {
    const min = +el.dataset.fit, lines = +el.dataset.lines || 0;
    const over = () => { const cs = getComputedStyle(el), lh = parseFloat(cs.lineHeight) || parseFloat(cs.fontSize) * 1.15;
      // Glyphs may hang a few pixels below the line box, so allow a third of a line of slack.
      return el.scrollWidth > el.clientWidth + 1 || el.scrollHeight > el.clientHeight + lh / 3 || (lines && Math.round(el.scrollHeight / lh) > lines); };
    let fs = parseFloat(getComputedStyle(el).fontSize);
    while (over() && fs > min) { fs -= 2; el.style.fontSize = fs + 'px'; }
    if (over()) return el.textContent.trim().slice(0, 40);
  }
  return null;
})()`;
const page = (body) => `<style>${CSS}</style>${body}`;

// --- validation: each returns an error string, or null when the template can render --------
const need = (cond, msg) => { if (!cond) throw new Error(msg); };
const beat = (id, what) => need(CLIPS.includes(id), `${what}: sourceBeat "${id}" is not a clip beat`);
const check = {
  release(r) {
    need(r.name && r.version, 'needs name and version');
    need((r.items || []).length >= 2, 'needs at least 2 items, each shown in the video');
    let last = -1;
    for (const it of r.items) {
      beat(it.sourceBeat, `item "${it.text}"`);
      const i = CLIPS.indexOf(it.sourceBeat), from = it.fromBeat ? CLIPS.indexOf(it.fromBeat) : i;
      if (it.fromBeat) need(from >= 0 && from <= i, `item "${it.text}": fromBeat "${it.fromBeat}" must be a clip beat no later than its sourceBeat`);
      need(from > last, `items must follow the video's order; "${it.text}" (${it.fromBeat || it.sourceBeat}) comes earlier`);
      last = i;
    }
  },
  number(n) {
    need(n.value && n.label && n.caption && n.card?.shot && n.card?.crop, 'needs value, label, caption and card {shot, crop}');
    beat(n.sourceBeat, 'number');
    const v = shot(n.verifyShot || n.card.shot);
    for (const val of [n.value, n.before].filter((x) => x !== undefined))
      need(textIn(v, [0, 0, W, H]).includes(String(val)), `"${val}" does not appear on ${n.verifyShot || n.card.shot}; the headline must be on screen`);
    const c = shot(n.card.shot), seen = textIn(c, n.card.crop);
    need(!seen.includes(String(n.value)), `the card shows the headline value "${n.value}" again; crop it to a second fact`);
    for (const x of numbers(n.caption)) need(seen.includes(x), `caption number "${x}" is not visible in the card's crop`);
  },
  zoom(z) {
    need(z.shot && z.element, 'needs shot and element (a box name)');
    beat(z.sourceBeat, 'zoom');
    zoomGeometry(z);
  },
  compare(c) {
    need(c.left && c.right, 'needs left and right');
    need(['same-time', 'states'].includes(c.mode || 'same-time'), 'mode is same-time or states');
    for (const side of [c.left, c.right]) { need(side.shot && side.item && side.label, 'each side needs shot, item and label'); beat(side.sourceBeat, 'compare'); boxOf(shot(side.shot), side.item, 'compare'); }
    if (c.mode === 'states') need(CLIPS.indexOf(c.left.sourceBeat) < CLIPS.indexOf(c.right.sourceBeat), 'states: the left beat must come before the right beat');
    else need(!/^(before|after)$/i.test(c.left.label) && !/^(before|after)$/i.test(c.right.label), 'Before/After labels need mode "states"');
  },
  cards(p) {
    const cards = p.cards || [];
    need(cards.length >= 1 && cards.length <= 2, 'cards needs 1-2 screenshot cards');
    for (const c of cards) shot(c.shot);
    need((p.chips || []).length <= 3, 'cards allows at most 3 chips');
    for (const c of p.chips || []) need(c.length <= 40, `chip "${c}" is longer than 40 characters`);
  },
};

export function choosePoster(cfg) {
  const p = cfg.poster || {}, warnings = [];
  const valid = (t) => { try { check[t](t === 'cards' ? p : p[t]); return true; } catch (e) { warnings.push(`${t}: ${e.message}`); return false; } };
  const eligible = TEMPLATES.filter((t) => p[t]).filter(valid);
  let order = [];
  if (p.template && p.template !== 'cards') {
    if (eligible.includes(p.template)) order = [p.template];
    else if (!p[p.template]) warnings.push(`${p.template}: poster.template names it but poster.${p.template} is missing`);
  } else if (!p.template && eligible.length === 1) order = eligible;
  else if (!p.template && eligible.length > 1) warnings.push(`several templates fit (${eligible.join(', ')}); set poster.template to pick one`);
  if (!valid('cards')) {
    if (!order.length) throw new Error(`poster: cards cannot render and no other template applies.\n  ${warnings.join('\n  ')}`);
  } else order.push('cards');
  return {
    order, warnings, eligible,
    checkBeats: (t) => t === 'release' ? p.release.items.map((i) => i.sourceBeat)
      : t === 'number' || t === 'zoom' ? [p[t].sourceBeat]
      : t === 'compare' ? [p.compare.left.sourceBeat, p.compare.right.sourceBeat] : [],
  };
}

// --- zoom geometry: page dimmed on the left, the element enlarged 1.5-2x beside it ----------
function zoomGeometry(z) {
  const s = shot(z.shot), el = boxOf(s, z.element, 'zoom'), pad = 14;
  const box = [el[0] - pad, el[1] - pad, el[2] + 2 * pad, el[3] + 2 * pad];
  const ctx = z.context || [0, 0, W, H];
  need(inside(box, ctx), 'zoom: the element is outside the context crop');
  const area = { x: 40, y: 30, w: 930, h: 500 }, k = Math.min(area.w / ctx[2], area.h / ctx[3]);
  const map = (b) => [area.x + (b[0] - ctx[0]) * k, area.y + (b[1] - ctx[1]) * k, b[2] * k, b[3] * k];
  const src = map(box), room = { w: W - 80 - (src[0] + src[2] + 60), h: 430 };
  const m = Math.min(2, (W - 80 - 560) / src[2], room.h / src[3]);
  need(m >= 1.5, `zoom: the element can only be enlarged ${m.toFixed(2)}x here; it needs 1.5x`);
  const inset = [W - 80 - src[2] * m, 60, src[2] * m, src[3] * m];
  need(!overlaps(inset, src), 'zoom: the enlarged view would cover the element itself');
  for (const a of z.avoid || []) {
    const ab = boxOf(s, a, 'zoom'); if (!overlaps(ab, ctx)) continue;
    need(!overlaps(inset, map(ab)), `zoom: the enlarged view would cover "${a}"`);
  }
  return { s, box, ctx, k, area, src, inset, ring: ringPad(s, el) };
}

// --- templates -----------------------------------------------------------------------------
// fit: shrink a long kicker to stay inside its width (down to fit px) instead of running into the layout beside it.
const kicker = (p, pos, fit) => `<div class="k" ${fit ? `data-fit="${fit}" data-lines="1"` : ''} style="position:absolute;${pos}">${esc(p.kicker || '')}</div>`;
const render = {
  cards(p) {
    // Up to two cards: a large one top right and a smaller one below it. x, y crop the shot.
    const slots = [{ left: 770, top: 70, w: 760, h: 400, rot: -2 }, { left: 830, top: 540, w: 700, h: 270, rot: 1.5 }];
    if (p.cards.length === 1) slots[0] = { left: 760, top: 150, w: 780, h: 560, rot: -1.5 };
    const cards = p.cards.map((c, i) => {
      const s = slots[i], sc = c.scale || 0.66, sh = shot(c.shot);
      const tag = c.chip ? `<div class="tag">${c.chip}</div>` : '';
      return `<div style="position:absolute;left:${s.left}px;top:${s.top}px;transform:rotate(${s.rot}deg)">
        <div class="card" style="position:relative;background:#fff">${crop(sh, [c.x || 0, c.y || 0, s.w / sc], s.w, s.h)}</div>${tag}</div>`;
    }).join('');
    return page(`<style>.txt{position:absolute;left:96px;top:110px;width:610px}
      h1{font-size:74px;line-height:1.05;margin:0 0 36px;font-weight:800;max-height:320px}
      .chips{display:flex;flex-direction:column;gap:14px}.chip{font-size:40px;line-height:1.1;color:${brand.muted};display:flex;align-items:center;gap:16px;max-height:92px}
      .n,.tag{flex:none;border-radius:50%;background:${brand.bar[0]};color:${brand.bg};font-weight:800;display:grid;place-items:center}
      .n{width:46px;height:46px;font-size:26px}
      .tag{position:absolute;top:-22px;left:-22px;width:52px;height:52px;font-size:28px;box-shadow:0 6px 16px rgba(0,0,0,.35)}</style>
      <div class="txt"><div class="k">${esc(p.kicker || '')}</div><h1 data-fit="72" data-lines="4">${esc(p.title)}</h1>
      <div class="chips">${(p.chips || []).map((c, i) => `<div class="chip"><span class="n">${i + 1}</span><span data-fit="40" data-lines="2" style="max-height:92px">${esc(c)}</span></div>`).join('')}</div></div>
      ${play(p)}${cards}`);
  },
  number(p) {
    const n = p.number, s = shot(n.card.shot), cr = snapLines(s, n.card.crop), [, , cw, ch] = cr, dw = 780, dh = Math.min(380, (ch * dw) / cw);
    const before = n.before !== undefined ? `<s>${esc(n.before)}</s>→` : '';
    return page(`<style>.v{position:absolute;left:88px;top:180px;width:640px;height:200px;font-size:180px;font-weight:900;line-height:1.1;letter-spacing:-.04em;white-space:nowrap}
      .v s{text-decoration:none;color:rgba(255,255,255,.6)}.v b{color:${GOOD}}
      .u{position:absolute;left:96px;top:410px;width:600px;height:170px;font-size:44px;font-weight:700;line-height:1.2}
      .cap{position:absolute;left:760px;width:780px;height:110px;font-size:40px;font-weight:700;line-height:1.2}</style>
      ${kicker(p, 'left:96px;top:110px')}
      <div class="v" data-fit="72"><span>${before}<b>${esc(n.value)}</b></span></div>
      <div class="u" data-fit="40" data-lines="3">${esc(n.label)}</div>
      <div class="card" style="left:760px;top:${430 - dh / 2 - 60}px">${crop(s, cr, dw, dh, '-webkit-mask-image:linear-gradient(#000 75%,transparent)')}</div>
      <div class="cap" style="top:${430 + dh / 2 - 30}px" data-fit="40" data-lines="2">${esc(n.caption)}</div>${play(p)}`);
  },
  compare(p) {
    const c = p.compare, pw = 690, ph = 330, scale = 1.2;
    const side = (sd, left) => {
      const s = shot(sd.shot), it = hug(s, boxOf(s, sd.item, 'compare')), w = pw / scale;
      const want = sd.crop || [Math.max(0, it[0] - 24), Math.max(0, it[1] - (ph / scale) * 0.3), w, ph / scale];
      const cr = snapLines(s, want), k = pw / cr[2], pad = ringPad(s, it);
      const ring = [left + (it[0] - cr[0] - pad) * k, 300 + (it[1] - cr[1] - pad) * k, (it[2] + 2 * pad) * k, (it[3] + 2 * pad) * k];
      return { html: `<div style="position:absolute;left:${left}px;top:240px;width:${pw}px"><div style="font-size:40px;font-weight:800;margin-bottom:16px;height:44px" data-fit="40" data-lines="1">${esc(sd.label)}</div>
        <div class="card" style="position:relative;outline-color:rgba(255,255,255,.25)">${crop(s, cr, pw, cr[3] * k, '-webkit-mask-image:linear-gradient(90deg,#000 88%,transparent)')}</div></div>`, ring };
    };
    const L = side(c.left, 80), R = side(c.right, W - 80 - pw);
    const ring = (r) => `<div class="ring" style="left:${r[0]}px;top:${r[1]}px;width:${Math.min(r[2], pw)}px;height:${r[3]}px"></div>`;
    const y1 = L.ring[1] + L.ring[3] / 2, y2 = R.ring[1] + R.ring[3] / 2, x1 = Math.min(L.ring[0] + L.ring[2], 80 + pw), x2 = R.ring[0];
    return page(`${kicker(p, 'left:80px;top:64px')}<div style="position:absolute;left:80px;top:100px;width:1440px;height:90px;font-size:72px;font-weight:850" data-fit="72" data-lines="1">${esc(p.title)}</div>
      ${L.html}${R.html}${ring(L.ring)}${ring(R.ring)}
      <svg width="${W}" height="${H}" style="position:absolute;inset:0"><path d="M${x1} ${y1} C ${(x1 + x2) / 2} ${y1}, ${(x1 + x2) / 2} ${y2}, ${x2} ${y2}" fill="none" stroke="${HI}" stroke-width="5" stroke-dasharray="12 10"/></svg>
      ${play(p, 'left:80px;bottom:64px')}`);
  },
  // state.current: undefined for the poster (with the play button); 0 for the intro list; k to
  // mark item k as the one playing, with earlier items ticked and later ones dimmed.
  release(p, state = {}) {
    const r = p.release, n = r.items.length, cur = state.current;
    let items = r.items.map((it, i) => ({ ...it, n: i + 1 }));
    if (n > 6 && cur) { const a = Math.max(0, Math.min(cur - 3, n - 6)); items = items.slice(a, a + 6); }
    else if (n > 6) items = [...items.slice(0, 5), { more: n - 5 }];
    const head = `${kicker({ kicker: p.kicker || 'Release' }, `left:96px;top:96px;white-space:nowrap;width:${r.items.length <= 3 ? 1400 : 600}px;height:32px;margin:0`, 16)}`;
    const cls = (it) => !cur ? '' : it.n < cur ? 'done' : it.n === cur ? 'cur' : 'todo';
    const li = (it) => it.more ? `<li class="more"><span class="num" style="background:transparent;color:${GOOD}">+</span><span>${it.more} more</span></li>`
      : `<li class="${cls(it)}"><span class="num">${cls(it) === 'done' ? '✓' : it.n}</span><span data-fit="40" data-lines="2">${esc(it.text)}</span></li>`;
    const states = `<style>li.done,li.todo{opacity:.42}li.cur .num{box-shadow:0 0 0 6px ${HI}}li.cur span:last-child{color:#fff}</style>`;
    const play_ = cur === undefined ? play : () => '';
    if (items.length <= 3) {
      return page(`<style>.nm{position:absolute;left:96px;top:150px;width:1400px;height:80px;font-size:72px;font-weight:850;white-space:nowrap}
        .ver{position:absolute;left:90px;top:230px;width:900px;height:220px;font-size:200px;font-weight:900;letter-spacing:-.04em;color:${brand.muted};line-height:1.05;white-space:nowrap}
        ol{position:absolute;left:96px;right:96px;top:480px;margin:0;padding:0;list-style:none;display:grid;grid-template-columns:repeat(${items.length},1fr);gap:40px}
        li{border-top:6px solid ${GOOD};padding-top:24px;display:flex;flex-direction:column;gap:18px}
        li span:last-child{font-size:46px;font-weight:750;line-height:1.12;height:104px}</style>
        ${head}<div class="nm" data-fit="72">${esc(r.name)}</div><div class="ver" data-fit="72">${esc(r.version)}</div>
        <ol>${items.map(li).join('')}</ol>${states}${play_(p, 'left:96px;bottom:70px')}`);
    }
    return page(`<style>.l{position:absolute;left:96px;top:150px;width:580px}
      .nm{font-size:72px;font-weight:850;line-height:1.02;height:150px}
      .ver{font-size:200px;font-weight:900;letter-spacing:-.04em;color:${brand.muted};line-height:1.05;margin-top:20px;height:220px;white-space:nowrap}
      ol{position:absolute;left:740px;right:96px;top:96px;margin:0;padding:0;list-style:none}
      li{display:flex;gap:28px;align-items:center;padding:18px 0;border-top:3px solid rgba(255,255,255,.18)}
      li:first-child{border-top:6px solid ${GOOD}}
      li span:last-child{font-size:42px;font-weight:750;line-height:1.1;max-height:94px;flex:1}
      li.more span:last-child{color:${brand.muted};font-weight:600}</style>
      ${head}<div class="l"><div class="nm" data-fit="72" data-lines="2">${esc(r.name)}</div><div class="ver" data-fit="72">${esc(r.version)}</div></div>
      <ol>${items.map(li).join('')}</ol>${states}${play_(p, 'left:96px;bottom:70px')}`);
  },
  zoom(p) {
    const z = p.zoom, g = zoomGeometry(z), { s, box, ctx, k, area, src, inset } = g;
    const pageW = ctx[2] * k, pageH = ctx[3] * k, rp = g.ring * k;
    const ringBox = [src[0] - rp, src[1] - rp, src[2] + 2 * rp, src[3] + 2 * rp];
    return page(`<div style="position:absolute;left:${area.x}px;top:${area.y}px;border-radius:10px;overflow:hidden;opacity:.4">${crop(s, ctx, pageW, pageH)}</div>
      <div style="position:absolute;left:${src[0]}px;top:${src[1]}px">${crop(s, box, src[2], src[3])}</div>
      <div class="ring" style="left:${ringBox[0]}px;top:${ringBox[1]}px;width:${ringBox[2]}px;height:${ringBox[3]}px"></div>
      <svg width="${W}" height="${H}" style="position:absolute;inset:0"><line x1="${ringBox[0] + ringBox[2]}" y1="${ringBox[1]}" x2="${inset[0]}" y2="${inset[1]}" stroke="${HI}" stroke-width="4"/>
      <line x1="${ringBox[0] + ringBox[2]}" y1="${ringBox[1] + ringBox[3]}" x2="${inset[0]}" y2="${inset[1] + inset[3]}" stroke="${HI}" stroke-width="4"/></svg>
      <div style="position:absolute;left:${inset[0]}px;top:${inset[1]}px;outline:8px solid ${HI};border-radius:6px;overflow:hidden;box-shadow:0 30px 80px rgba(0,0,0,.6);background:#fff">${crop(s, box, inset[2], inset[3])}</div>
      <div style="position:absolute;left:0;top:560px;width:${W}px;height:${H - 560}px;background:${brand.bg}"></div>
      ${kicker(p, 'left:96px;top:590px')}
      <div style="position:absolute;left:96px;top:630px;width:1400px;height:90px;font-size:72px;font-weight:850;line-height:1.05;white-space:nowrap" data-fit="72">${esc(p.title)}</div>
      ${play(p, 'left:96px;bottom:50px')}`);
  },
};

export const renderPoster = (t, cfg) => render[t](cfg.poster);
// The release list at a point in the video: 0 for the intro, k while item k plays.
export const renderList = (cfg, current) => render.release(cfg.poster, { current });
// The corner label shown over every clip of item k: "k of n" and the item's text.
export const renderBadge = (cfg, k) => {
  const items = cfg.poster.release.items, it = items[k - 1];
  return `<style>body{background:transparent!important;margin:0}
    #b{position:absolute;left:0;top:0;display:inline-flex;align-items:center;gap:16px;padding:10px 26px 10px 10px;max-width:760px;
      border-radius:40px;background:${brand.bg};color:#fff;font-family:${brand.font};border:2px solid ${GOOD}}
    #b .num{flex:none;width:48px;height:48px;border-radius:50%;background:${GOOD};color:${brand.bg};font-weight:900;font-size:26px;display:grid;place-items:center}
    #b small{display:block;font-size:17px;font-weight:700;letter-spacing:.12em;text-transform:uppercase;color:${brand.muted}}
    #b b{display:block;font-size:26px;font-weight:750;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}</style>
    <div id="b"><span class="num">${k}</span><span><small>${k} of ${items.length}</small><b>${esc(it.text)}</b></span></div>`;
};
