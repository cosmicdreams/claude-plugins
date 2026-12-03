// Records one video per clip beat into clips/<id>.webm; writes clips/offsets.json (where the
// staging ends, marked by go()) and clips/choices.json (what each choose()/select() really picked).
// Usage: node record.mjs [beatId ...]. Beat actions live in actions.mjs.
// Beats that change the site run in order: reset the site before re-recording (see the README).
import fs from 'node:fs';
import { here, config, W, H, url, chromium, context } from './demo.mjs';
import { BEATS } from './actions.mjs';

const json = (f, fallback) => (fs.existsSync(f) ? JSON.parse(fs.readFileSync(f, 'utf8')) : fallback);
const offPath = here + 'clips/offsets.json', choicePath = here + 'clips/choices.json';
const offsets = json(offPath, {}), choices = json(choicePath, {});
fs.mkdirSync(here + 'clips', { recursive: true });
fs.mkdirSync(here + 'tmp/raw', { recursive: true });

// Injected into every page: a visible cursor (Playwright's is not recorded) and the .demo-ring highlight.
const overlay = (accent) => {
  const add = () => {
    if (document.getElementById('demo-cursor')) return;
    const c = document.createElement('div'); c.id = 'demo-cursor';
    c.style.cssText = `position:fixed;z-index:2147483647;pointer-events:none;width:22px;height:22px;margin:-11px 0 0 -11px;border-radius:50%;background:${accent}55;border:2px solid ${accent};left:-50px;top:-50px;transition:transform .12s`;
    document.documentElement.appendChild(c);
    addEventListener('mousemove', (e) => { c.style.left = e.clientX + 'px'; c.style.top = e.clientY + 'px'; }, true);
    addEventListener('mousedown', () => { c.style.transform = 'scale(.7)'; }, true);
    addEventListener('mouseup', () => { c.style.transform = ''; }, true);
  };
  document.readyState === 'loading' ? addEventListener('DOMContentLoaded', add) : add();
  const st = document.createElement('style');
  st.textContent = `.demo-ring{outline:4px solid ${accent}!important;outline-offset:10px;border-radius:6px}`;
  document.documentElement.appendChild(st);
};

const browser = await chromium();

async function beat(id, fn) {
  const ctx = await context(browser, { recordVideo: { dir: here + 'tmp/raw', size: { width: W, height: H } } });
  await ctx.addInitScript(overlay, config.brand?.accent || '#29a8e0');
  const page = await ctx.newPage();
  const born = Date.now();
  let t0 = null;
  const picked = (choices[id] = []);
  const loc = (l) => (typeof l === 'string' ? page.locator(l).first() : l);
  const wait = (ms) => page.waitForTimeout(ms);
  const scroll = (sel, pad, behavior) => page.evaluate(([s, p, b]) => {
    const e = document.querySelector(s); if (e) scrollTo({ top: e.getBoundingClientRect().top + scrollY - p, behavior: b });
  }, [sel, pad, behavior]);
  const point = async (l, ms = 900) => {
    const b = await loc(l).boundingBox();
    await page.mouse.move(b.x + Math.min(b.width / 2, 120), b.y + b.height / 2, { steps: 25 }); await wait(ms);
  };
  const record = (what, wanted, got, ok = got != null && String(got).includes(wanted)) => {
    picked.push({ what, wanted, got, ok });
    if (!ok) throw new Error(`${what}: wanted "${wanted}", got "${got}"`);
  };
  const h = {
    page, wait, point,
    go: () => { t0 = (Date.now() - born) / 1000; },                       // the viewer's clip starts here
    login: async (user, pass = user) => {                                    // staging: call before go()
      const l = config.login; await page.goto(url(l.path));
      await page.fill(l.user, user); await page.fill(l.pass, pass);
      await Promise.all([page.waitForNavigation(), page.click(l.submit)]);
    },
    open: async (p, sel, pad = 60) => {                                      // load, wait for images, jump to sel
      await page.goto(url(p), { waitUntil: 'networkidle' });
      await page.evaluate(async () => { for (const i of document.images) i.loading = 'eager';
        await Promise.all([...document.images].map((i) => (i.complete ? 0 : new Promise((r) => { i.onload = i.onerror = r; })))); });
      if (sel) await scroll(sel, pad, 'instant');
      await page.mouse.move(W - 260, H - 120); await wait(500);
    },
    scrollTo: async (sel, pad = 60) => { await scroll(sel, pad, 'smooth'); await wait(1400); },
    ring: (sel, on = true) => page.evaluate(([s, o]) => document.querySelector(s)?.classList.toggle('demo-ring', o), [sel, on]),
    type: async (l, text, delay = 90) => { await point(l, 300); await loc(l).click(); await loc(l).pressSequentially(text, { delay }); },
    click: async (l, ms = 500) => { await point(l, ms); await Promise.all([page.waitForLoadState('networkidle'), loc(l).click()]); },
    // Autocomplete: type, pick the option whose text is exactly `wanted`, verify the field holds it.
    choose: async (input, typed, wanted, options = config.autocomplete || '.ui-autocomplete li, [role="option"]') => {
      await point(input, 400); await loc(input).click(); await loc(input).fill('');
      await loc(input).pressSequentially(typed, { delay: 160 });
      const list = page.locator(options); await list.first().waitFor(); await wait(900);
      const texts = (await list.allTextContents()).map((t) => t.trim());
      const i = texts.indexOf(wanted);
      if (i < 0) record(`choose ${typed}`, wanted, `no exact option among: ${texts.join(' | ')}`, false);
      await point(list.nth(i), 700); await list.nth(i).click(); await wait(600);
      record(`choose ${typed}`, wanted, await loc(input).inputValue());
    },
    // <select>: pick by exact label and verify it is the selected option.
    select: async (sel, label) => {
      await point(sel, 500); await loc(sel).selectOption({ label }); await wait(600);
      record(`select ${sel}`, label, await loc(sel).evaluate((e) => e.selectedOptions[0]?.textContent.trim()));
    },
    // Anything else worth proving: expectText('h1', 'Order 42 paid') records what the page really says.
    expectText: async (sel, wanted) => {
      const got = (await loc(sel).innerText()).replace(/\s+/g, ' ').trim();
      record(`text ${sel}`, wanted, got, got === wanted);
    },
  };
  try {
    await fn(h);
  } finally {
    const video = page.video();
    await ctx.close();
    fs.renameSync(await video.path(), `${here}clips/${id}.webm`);
    if (t0 === null) console.log(id, 'warning: go() never called, so the staging stays in the clip');
    offsets[id] = Math.max(0, (t0 ?? 0) - 0.1);
    fs.writeFileSync(offPath, JSON.stringify(offsets, null, 1));
    fs.writeFileSync(choicePath, JSON.stringify(choices, null, 1));
  }
  console.log(id, 'ok, trim', offsets[id].toFixed(2), picked.length ? `choices ${picked.map((c) => c.got).join(' | ')}` : '');
}

const want = process.argv.slice(2).length ? process.argv.slice(2) : Object.keys(BEATS);
let failed = 0;
for (const id of want) {
  if (!BEATS[id]) { console.log(id, 'FAILED no such beat in actions.mjs'); failed++; continue; }
  try { await beat(id, BEATS[id]); } catch (e) { console.log(id, 'FAILED', e.message.split('\n')[0]); failed++; }
}
await browser.close();
process.exit(failed ? 1 : 0);
