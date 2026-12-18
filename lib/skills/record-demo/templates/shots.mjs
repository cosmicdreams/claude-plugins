// Clean screenshots for the poster: shots/<name>.png for each entry in beats.json "shots".
// No injected cursor or ring here, so nothing from the recording leaks into the thumbnail.
// Shots are taken at shot_scale (default 2x) so enlarged crops stay sharp. Beside each PNG,
// shots/<name>.json records the scale, the box of each named selector in "boxes" and every
// visible line of text with its box, so slides.mjs can place rings and check what a crop shows.
import fs from 'node:fs';
import { here, config, url, chromium, context } from './demo.mjs';

fs.mkdirSync(here + 'shots', { recursive: true });
const scale = config.shot_scale || 2;
const browser = await chromium();
const page = await (await context(browser, { deviceScaleFactor: scale })).newPage();
if (config.shots_login) {
  const l = config.login, [user, pass = user] = config.shots_login;
  await page.goto(url(l.path)); await page.fill(l.user, user); await page.fill(l.pass, pass);
  await Promise.all([page.waitForNavigation(), page.click(l.submit)]);
}
for (const s of config.shots || []) {
  await page.goto(s.path.startsWith('file:') ? s.path : url(s.path), { waitUntil: 'networkidle' });
  if (s.scrollTo) await page.evaluate((sel) => { const e = document.querySelector(sel); if (e) scrollTo(0, e.getBoundingClientRect().top + scrollY - 40); }, s.scrollTo);
  await page.waitForTimeout(400);
  await page.screenshot({ path: `${here}shots/${s.name}.png` });
  const info = await page.evaluate((sels) => {
    const box = (b) => [b.x, b.y, b.width, b.height].map(Math.round);
    const boxes = {};
    for (const [k, sel] of Object.entries(sels || {})) {
      const e = document.querySelector(sel);
      boxes[k] = e ? box(e.getBoundingClientRect()) : null;
    }
    const texts = [], walk = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
    for (let n; (n = walk.nextNode()) && texts.length < 5000;) {
      const t = n.textContent.replace(/\s+/g, ' ').trim();
      if (!t || !n.parentElement || getComputedStyle(n.parentElement).visibility === 'hidden') continue;
      const r = document.createRange(); r.selectNodeContents(n);
      for (const b of r.getClientRects()) if (b.width && b.height && b.bottom > 0 && b.top < innerHeight) texts.push({ t, b: box(b) });
    }
    return { boxes, texts };
  }, s.boxes);
  for (const [k, v] of Object.entries(info.boxes)) if (!v) console.error(`shots/${s.name}: box "${k}" matched nothing`);
  fs.writeFileSync(`${here}shots/${s.name}.json`, JSON.stringify({ scale, ...info }));
  console.log(`shots/${s.name}.png`);
}
await browser.close();
