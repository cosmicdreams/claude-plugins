// Clean screenshots for the poster cards: shots/<name>.png for each entry in beats.json "shots".
// No injected cursor or ring here, so nothing from the recording leaks into the thumbnail.
import fs from 'node:fs';
import { here, config, url, chromium, context } from './demo.mjs';

fs.mkdirSync(here + 'shots', { recursive: true });
const browser = await chromium();
const page = await (await context(browser)).newPage();
if (config.shots_login) {
  const l = config.login, [user, pass = user] = config.shots_login;
  await page.goto(url(l.path)); await page.fill(l.user, user); await page.fill(l.pass, pass);
  await Promise.all([page.waitForNavigation(), page.click(l.submit)]);
}
for (const s of config.shots || []) {
  await page.goto(url(s.path), { waitUntil: 'networkidle' });
  if (s.scrollTo) await page.evaluate((sel) => { const e = document.querySelector(sel); if (e) scrollTo(0, e.getBoundingClientRect().top + scrollY - 40); }, s.scrollTo);
  await page.waitForTimeout(400);
  await page.screenshot({ path: `${here}shots/${s.name}.png` });
  console.log(`shots/${s.name}.png`);
}
await browser.close();
