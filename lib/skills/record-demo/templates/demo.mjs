// Shared by record.mjs, shots.mjs and slides.mjs: config from beats.json, Playwright, brand CSS.
// Playwright resolves from PLAYWRIGHT (a playwright package folder) or from node_modules
// beside this file (npm i -D playwright && npx playwright install chromium).
import fs from 'node:fs';
import path from 'node:path';
import { createRequire } from 'node:module';
import { pathToFileURL } from 'node:url';

export const here = path.dirname(new URL(import.meta.url).pathname) + '/';
export const config = JSON.parse(fs.readFileSync(here + 'beats.json', 'utf8'));
export const [W, H] = config.viewport || [1600, 900];
export const SITE = (process.env.SITE || config.site || '').replace(/\/$/, '');
export const url = (p) => (/^https?:/.test(p) ? p : SITE + p);

export async function chromium() {
  const entry = process.env.PLAYWRIGHT
    ? path.join(process.env.PLAYWRIGHT, 'index.js')
    : createRequire(here + 'demo.mjs').resolve('playwright');
  const pw = await import(pathToFileURL(entry));
  return (pw.default || pw).chromium.launch({ ...(config.browser || {}) });
}

export const context = (browser, extra = {}) =>
  browser.newContext({ viewport: { width: W, height: H }, ignoreHTTPSErrors: true, ...extra });

export const esc = (s) => String(s).replace(/&/g, '&amp;').replace(/</g, '&lt;');
export const img = (file) => 'data:image/png;base64,' + fs.readFileSync(file).toString('base64');

const b = { bg: '#0d1b46', text: '#fff', muted: '#dbe7ff', accent: '#4fb8f0', bar: ['#29a8e0', '#c9c3f4'],
  font: '"Helvetica Neue", Arial, sans-serif', ...(config.brand || {}) };
export const brand = b;
export const baseCss = `body{margin:0;width:${W}px;height:${H}px;overflow:hidden;position:relative;background:${b.bg};color:${b.text};
 font-family:${b.font};background-image:radial-gradient(rgba(255,255,255,.08) 1.5px,transparent 1.5px);background-size:22px 22px}
.k{color:${b.accent};letter-spacing:.14em;text-transform:uppercase;font-weight:700;font-size:24px;margin-bottom:26px}
.bar{position:absolute;left:0;bottom:0;height:14px;width:100%;background:linear-gradient(90deg,${b.bar.join(',')})}`;
