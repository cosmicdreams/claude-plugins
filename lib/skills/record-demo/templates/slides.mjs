// Renders slides/<id>.png for each slide beat and slides/poster.png, the first frame and thumbnail.
// The poster is title + real screenshots (node shots.mjs first): a text-only frame earns no click.
// Images go in as data URIs because setContent pages may not load file:// URLs.
import fs from 'node:fs';
import { here, config, W, H, brand, baseCss, esc, img, chromium } from './demo.mjs';

fs.mkdirSync(here + 'slides', { recursive: true });
const browser = await chromium();
const page = await browser.newPage({ viewport: { width: W, height: H } });
const render = async (html, file) => {
  await page.setContent(`<!doctype html><html><head><style>${baseCss}</style></head><body>${html}<div class="bar"></div></body></html>`, { waitUntil: 'load' });
  await page.screenshot({ path: here + file });
  console.log(file);
};

for (const b of config.beats.filter((x) => x.kind === 'slide')) {
  await render(`<style>.wrap{position:absolute;left:140px;right:180px;top:170px}
    h1{font-size:68px;line-height:1.08;margin:0 0 54px;font-weight:700}
    ul{padding-left:34px;margin:0} li{font-size:34px;line-height:1.35;margin:0 0 22px;color:${brand.muted}}</style>
    <div class="wrap"><div class="k">${esc(b.kicker || '')}</div><h1>${esc(b.title)}</h1>
    <ul>${(b.body || []).map((l) => `<li>${esc(l)}</li>`).join('')}</ul></div>`, `slides/${b.id}.png`);
}

// The poster is the thumbnail: it must show the real product, so it needs at least one screenshot card.
const p = config.poster;
const missing = (p?.cards || []).map((c) => `shots/${c.shot}.png`).filter((f) => !fs.existsSync(here + f));
if (!p?.cards?.length || missing.length) {
  console.error(`poster needs 1-2 cards from real screenshots${missing.length ? `; missing ${missing.join(', ')} (run node shots.mjs)` : ''}`);
  await browser.close();
  process.exit(1);
}
{
  // Up to two cards: a large one top right and a smaller one below it. x, y crop the shot (in shot pixels).
  const slots = [{ left: 770, top: 70, w: 760, h: 400, rot: -2 }, { left: 830, top: 540, w: 700, h: 270, rot: 1.5 }];
  const cards = (p.cards || []).slice(0, 2).map((c, i) => {
    const s = slots[i], sc = c.scale || 0.66;
    return `<div class="card" style="left:${s.left}px;top:${s.top}px;width:${s.w}px;height:${s.h}px;transform:rotate(${s.rot}deg)">
      <div class="crop" style="width:${s.w}px;height:${s.h}px;background-image:url('${img(`${here}shots/${c.shot}.png`)}');
      background-size:${W * sc}px auto;background-position:-${(c.x || 0) * sc}px -${(c.y || 0) * sc}px"></div><div class="tag">${i + 1}</div></div>`;
  }).join('');
  await render(`<style>.txt{position:absolute;left:96px;top:120px;width:610px}
    h1{font-size:74px;line-height:1.05;margin:0 0 40px;font-weight:800}
    .chips{display:flex;flex-direction:column;gap:16px} .chip{font-size:30px;color:${brand.muted};display:flex;align-items:center;gap:16px}
    .n,.tag{flex:none;border-radius:50%;background:${brand.bar[0]};color:${brand.bg};font-weight:800;display:grid;place-items:center}
    .n{width:46px;height:46px;font-size:26px}
    .tag{position:absolute;top:-22px;left:-22px;width:52px;height:52px;font-size:28px;box-shadow:0 6px 16px rgba(0,0,0,.35)}
    .play{position:absolute;left:96px;bottom:96px;display:flex;align-items:center;gap:20px;font-size:28px;font-weight:700}
    .btn{width:84px;height:84px;border-radius:50%;background:#fff;display:grid;place-items:center;box-shadow:0 10px 30px rgba(0,0,0,.4)}
    .btn:after{content:"";margin-left:8px;border-left:30px solid ${brand.bg};border-top:19px solid transparent;border-bottom:19px solid transparent}
    .card{position:absolute;background:#fff;border-radius:14px;box-shadow:0 24px 60px rgba(0,0,0,.5)}
    .crop{background-repeat:no-repeat;border-radius:14px}</style>
    <div class="txt"><div class="k">${esc(p.kicker || '')}</div><h1>${esc(p.title)}</h1>
    <div class="chips">${(p.chips || []).map((c, i) => `<div class="chip"><span class="n">${i + 1}</span>${esc(c)}</div>`).join('')}</div></div>
    <div class="play"><div class="btn"></div>${esc(p.runtime || '')} walkthrough</div>${cards}`, 'slides/poster.png');
}
await browser.close();
