// Reproduction: re-run failing browser checks, one page-state and browser at a time, on a fresh
// browser context and a settled page, with the pointer parked. It calls the same detector functions
// as run.mjs; a reporter that skips every check not asked for keeps the work to the checks under test.
// Which element a row is about, and whether that is the cause, is decided by repro.py.
//
//   node repro.mjs --targets <targets.json> --out <dir> [--benchmark <dir>]
//
// targets.json: {"origin": "https://<site>/", "items": [{"key", "page", "state": null | {name, steps},
//   "browser", "checks": [names], "contrast": [raw selectors]}]}
// Writes <out>/observed.json: [{"key", "rows", "contrast", "before", "after", "ms", "error"}] and the
// before and after screenshots under <out>/<key>/.
import { chromium, firefox, webkit } from 'playwright';
import { mkdir, readFile, writeFile } from 'node:fs/promises';
import { join, resolve } from 'node:path';
import { parseArgs } from 'node:util';
import { localProxy } from './network.mjs';
import { captureContrast } from './contrast.mjs';
import { replay, validateStates } from './states.mjs';
import * as keyboard from './checks/keyboard.mjs';
import * as interaction from './checks/interaction.mjs';
import * as layout from './checks/layout.mjs';
import * as semantics from './checks/semantics.mjs';
import * as motion from './checks/motion.mjs';
import * as forms from './checks/forms.mjs';

const engines = { chromium, firefox, webkit };
const families = { semantics, keyboard, interaction, layout, motion, forms };
const desktop = { width: 1280, height: 800 };
const { values: options } = parseArgs({ options: {
  targets: { type: 'string' }, out: { type: 'string' }, benchmark: { type: 'string' },
} });
if (!options.targets || !options.out) throw new Error('Usage: node repro.mjs --targets <targets.json> --out <dir> [--benchmark <dir>]');
const doc = JSON.parse(await readFile(options.targets, 'utf8'));
const origin = new URL(doc.origin);
if (origin.protocol !== 'https:' || origin.href !== origin.origin + '/') throw new Error('Expected an HTTPS origin without a path');
const served = new Map();
if (options.benchmark) {
  const answers = JSON.parse(await readFile(join(options.benchmark, 'answers.json'), 'utf8'));
  for (const entry of answers.pages) served.set(entry.path, await readFile(resolve(options.benchmark, entry.file), 'utf8'));
}
export const SEARCH_PATH = /\/search(?:\/|$|[-_?])/i;
export const SEARCH_PARAM = /^(?:keywords?|search|search_api_fulltext|q|query|keys|term|s)$/i;
const reason = error => String(error?.message || error).split('\n')[0];

// A settled page: loaded, network quiet, fonts ready and no finite animation still running (within
// 8 s), so a load animation or a script that acts once while the page starts has finished.
async function settle(page) {
  await page.waitForLoadState('load', { timeout: 15000 }).catch(() => {});
  await page.waitForLoadState('networkidle', { timeout: 5000 }).catch(() => {});
  await page.evaluate(() => document.fonts.ready.then(() => {}));
  await page.waitForFunction(() => !document.getAnimations().some(animation => animation.playState === 'running' &&
    Number.isFinite(animation.effect?.getComputedTiming().endTime)), null, { timeout: 8000, polling: 100 }).catch(() => {});
  await page.waitForTimeout(300);
}

async function reproduce(browser, item, folder) {
  const rows = [];
  const wanted = new Set(item.checks);
  const state = item.state ? validateStates([item.state])[0] : null;
  let submitOpen = false;
  const context = await browser.newContext({ ignoreHTTPSErrors: true, serviceWorkers: 'block', viewport: desktop });
  try {
    context.setDefaultTimeout(1700);
    await context.route('**/*', route => {
      const request = route.request();
      const url = new URL(request.url());
      const posting = submitOpen && request.method() === 'POST' && !forms.SKIP_PATH.test(url.pathname);
      // A site search can reach an external index from the server, so reproduction never sends one.
      if (SEARCH_PATH.test(url.pathname) || [...url.searchParams.keys()].some(key => SEARCH_PARAM.test(key))) return route.abort();
      if (url.origin !== origin.origin || !(['GET', 'HEAD'].includes(request.method()) || posting)) return route.abort();
      if (!options.benchmark) return route.continue();
      return served.has(url.pathname) && request.resourceType() === 'document'
        ? route.fulfill({ contentType: 'text/html; charset=utf-8', body: served.get(url.pathname) }) : route.abort();
    });
    await context.routeWebSocket('**/*', socket => socket.close());
    await context.addInitScript(() => {
      document.addEventListener('submit', event => { if (!window.__assessAllowSubmit) event.preventDefault(); }, true);
      const nativeSubmit = HTMLFormElement.prototype.submit;
      HTMLFormElement.prototype.submit = function () { if (window.__assessAllowSubmit) nativeSubmit.call(this); };
    });
    const page = await context.newPage();
    // The motion checks watch what a page does by itself from the moment it loads, so their page is
    // loaded fresh but not settled; every other check reads a settled page.
    const reset = async (settled = true) => {
      const response = await page.goto(new URL(item.page, origin).href, { waitUntil: 'domcontentloaded', timeout: 15000 });
      if (!response?.ok()) throw new Error(`Page returned HTTP ${response?.status() ?? 'unknown'}`);
      if (!settled) return;
      await settle(page);
      if (state) {
        await replay(page, state);
        await settle(page);
      }
      await page.mouse.move(0, 0);
    };
    // Only the checks under test run; every other check is skipped and records nothing.
    const check = async (criterion, name, detect, viewport = `${desktop.width}x${desktop.height}`) => {
      if (!wanted.has(name)) return undefined;
      let result = null, evidence;
      try {
        [result, evidence] = await detect();
      } catch (error) {
        evidence = { reason: reason(error) };
      }
      rows.push({ criterion, check: name, page: item.page, state: state?.name ?? null, browser: item.browser, viewport,
        result: result === true ? 'pass' : result === false ? 'fail' : 'inconclusive', evidence: JSON.stringify(evidence ?? {}) });
      return result;
    };
    const save = async (file, data) => {
      await writeFile(join(folder, file), data);
      return file;
    };
    await reset();
    await page.screenshot({ path: join(folder, 'before.png'), animations: 'disabled', timeout: 10000 }).catch(() => {});
    for (const [name, family] of Object.entries(families)) {
      if (!family.checks.some(check => wanted.has(check))) continue;
      await page.setViewportSize(desktop);
      await reset(family !== motion);
      await family.run({ page, reset: () => reset(family !== motion), check, browser: item.browser, focusSample: async () => {},
        popupSample: async () => null, selfTest: false, scripted: Boolean(state), save,
        allowSubmit: open => { submitOpen = open; } });
    }
    let contrast = [];
    if (item.contrast?.length) {
      await page.setViewportSize(desktop);
      await reset();
      const selectors = new Set(item.contrast);
      await mkdir(join(folder, 'contrast'), { recursive: true });
      contrast = (await captureContrast(page, join(folder, 'contrast'), 'contrast')).rows
        .filter(row => selectors.has(row.selector));
    }
    await page.setViewportSize(desktop);
    await page.screenshot({ path: join(folder, 'after.png'), animations: 'disabled', timeout: 10000 }).catch(() => {});
    return { rows, contrast };
  } finally {
    await context.close().catch(() => {});
  }
}

function launch(name, proxy) {
  return engines[name].launch({
    proxy: { server: proxy.server },
    ...(name === 'chromium' ? { args: ['--proxy-bypass-list=<-loopback>'] } : {}),
    ...(name === 'firefox' ? { firefoxUserPrefs: {
      'network.proxy.no_proxies_on': '', 'network.proxy.allow_hijacking_localhost': true,
    } } : {}),
  });
}

await mkdir(options.out, { recursive: true });
const proxy = await localProxy(origin, Boolean(options.benchmark));
const observed = [];
const browsers = {};
try {
  for (const item of doc.items) {
    if (!Object.hasOwn(engines, item.browser)) throw new Error('Unknown browser');
    const folder = join(options.out, item.key);
    await mkdir(folder, { recursive: true });
    const started = Date.now();
    let result = { rows: [], contrast: [] }, error = null;
    try {
      if (!browsers[item.browser]?.isConnected()) browsers[item.browser] = await launch(item.browser, proxy);
      result = await reproduce(browsers[item.browser], item, folder);
    } catch (failure) {
      error = reason(failure);
    }
    observed.push({ key: item.key, ...result, error, ms: Date.now() - started,
      before: join(item.key, 'before.png'), after: join(item.key, 'after.png') });
    console.log(`repro ${item.browser} ${item.page} ${item.state?.name ?? 'baseline'}: ${error ?? `${result.rows.length + result.contrast.length} readings`}`);
  }
} finally {
  for (const browser of Object.values(browsers)) await browser.close().catch(() => {});
  await proxy.close();
}
await writeFile(join(options.out, 'observed.json'), JSON.stringify(observed, null, 1) + '\n');
