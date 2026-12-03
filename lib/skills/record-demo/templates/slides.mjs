// Renders slides/<id>.png for each slide beat and slides/poster.png, the first frame and thumbnail.
// The poster picks one of five templates (see poster.mjs) and writes slides/poster.json: the
// template used, any fallback warnings, and the beats to check the poster's claims against.
// With the release poster it also renders the list as the video moves through it (compose.py
// shows these): slides/list-0.png for the intro, slides/list-<k>.png before item k, and
// slides/badge-<k>.png, the corner label over item k's clips.
// Images go in as data URIs because setContent pages may not load file:// URLs.
import fs from 'node:fs';
import { here, config, W, H, brand, baseCss, esc, chromium } from './demo.mjs';
import { choosePoster, renderPoster, renderList, renderBadge, FIT_JS } from './poster.mjs';

fs.mkdirSync(here + 'slides', { recursive: true });
const browser = await chromium();
const page = await browser.newPage({ viewport: { width: W, height: H } });
const load = (html) => page.setContent(`<!doctype html><html><head><style>${baseCss}</style></head><body>${html}<div class="bar"></div></body></html>`, { waitUntil: 'load' });

for (const b of config.beats.filter((x) => x.kind === 'slide')) {
  await load(`<style>.wrap{position:absolute;left:140px;right:180px;top:170px}
    h1{font-size:68px;line-height:1.08;margin:0 0 54px;font-weight:700}
    ul{padding-left:34px;margin:0} li{font-size:34px;line-height:1.35;margin:0 0 22px;color:${brand.muted}}</style>
    <div class="wrap"><div class="k">${esc(b.kicker || '')}</div><h1>${esc(b.title)}</h1>
    <ul>${(b.body || []).map((l) => `<li>${esc(l)}</li>`).join('')}</ul></div>`);
  await page.screenshot({ path: `${here}slides/${b.id}.png` });
  console.log(`slides/${b.id}.png`);
}

// Try the chosen template; a template whose text cannot fit at the type floors falls back to cards.
const plan = choosePoster(config);
let out;
for (const t of plan.order) {
  let html;
  try { html = renderPoster(t, config); } catch (e) { plan.warnings.push(`${t}: ${e.message}`); continue; }
  await load(html);
  const overflow = await page.evaluate(FIT_JS);
  if (overflow && t !== 'cards') { plan.warnings.push(`${t}: "${overflow}" does not fit at its minimum size`); continue; }
  if (overflow) { plan.warnings.push(`cards: "${overflow}" does not fit at its minimum size`); break; }
  out = t; break;
}
if (!out) {
  console.error(`poster: no template could render.\n  ${plan.warnings.join('\n  ')}`);
  await browser.close();
  process.exit(1);
}
await page.screenshot({ path: here + 'slides/poster.png' });
if (out === 'release') {
  const items = config.poster.release.items;
  for (let k = 0; k <= items.length; k++) {
    await load(renderList(config, k));
    const overflow = await page.evaluate(FIT_JS);
    if (overflow) plan.warnings.push(`list-${k}: "${overflow}" does not fit at its minimum size`);
    await page.screenshot({ path: `${here}slides/list-${k}.png` });
  }
  for (let k = 1; k <= items.length; k++) {
    await page.setContent(`<!doctype html><html><body>${renderBadge(config, k)}</body></html>`);
    await page.locator('#b').screenshot({ path: `${here}slides/badge-${k}.png`, omitBackground: true });
  }
  console.log(`slides/list-0..${items.length}.png, slides/badge-1..${items.length}.png`);
}
const report = { template: out, warnings: plan.warnings, eligible: plan.eligible, check_beats: plan.checkBeats(out) };
fs.writeFileSync(here + 'slides/poster.json', JSON.stringify(report, null, 1));
console.log(`slides/poster.png (${out})`);
for (const w of plan.warnings) console.log(`  WARNING ${w}`);
if (report.check_beats.length) console.log(`  check the poster against the last frame of: ${report.check_beats.join(', ')}`);
await browser.close();
