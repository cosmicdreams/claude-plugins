import { chromium, firefox, webkit } from 'playwright';
import { createRequire } from 'node:module';
import { mkdir, readFile, writeFile } from 'node:fs/promises';
import { join, resolve } from 'node:path';
import { parseArgs } from 'node:util';
import { localProxy } from './network.mjs';
import { cleanFixture, crashFixture, fixture, motionFixture, reloadFixture } from './fixture.mjs';
import * as keyboard from './checks/keyboard.mjs';
import * as interaction from './checks/interaction.mjs';
import * as layout from './checks/layout.mjs';
import * as semantics from './checks/semantics.mjs';
import * as motion from './checks/motion.mjs';
import * as forms from './checks/forms.mjs';
import * as status from './status.mjs';
import { captureEvidence, observePage } from './evidence.mjs';
import { replay, validateStates } from './states.mjs';

const require = createRequire(import.meta.url);
const engines = { chromium, firefox, webkit };
const families = { semantics, keyboard, interaction, layout, motion, forms };
const desktop = { width: 1280, height: 800 };
const fixturePath = '/__a11y_fixture__';
const cleanPath = '/__a11y_fixture_clean__';
const motionPath = '/__a11y_fixture_motion__';
const reloadPath = '/__a11y_fixture_reload__';
const fixtures = { [fixturePath]: fixture, [cleanPath]: cleanFixture, [motionPath]: motionFixture, [reloadPath]: reloadFixture };
const args = process.argv.slice(2);
const { values: options } = parseArgs({ args, options: {
  pages: { type: 'string' },
  states: { type: 'string' },
  out: { type: 'string' },
  benchmark: { type: 'string' },
  'self-test': { type: 'boolean' },
  'jobs-per-browser': { type: 'string', default: '1' },
  browsers: { type: 'string', default: 'chromium,firefox,webkit' },
} });
if (!(options.pages || options.benchmark) || !options.out || (options.benchmark && (options.pages || options['self-test']))) {
  throw new Error('Usage: node run.mjs (--pages <pages.json> [--states <pages.json>] [--self-test] | --benchmark <dir>) --out <dir> [--browsers chromium,firefox,webkit] [--jobs-per-browser 1]');
}
const jobs = Number(options['jobs-per-browser']);
if (!Number.isInteger(jobs) || jobs < 1 || jobs > 3) throw new Error('Expected one to three jobs per browser');
const requested = [...new Set(options.browsers.split(',').map(value => value.trim()))];
if (requested.some(browser => !Object.hasOwn(engines, browser))) throw new Error('Unknown browser');

// The benchmark serves static pages with planted defects from <dir>/answers.json through the same
// route as the self-test, on a loopback origin no request can leave: nothing is fetched.
const benchmark = options.benchmark ? JSON.parse(await readFile(join(options.benchmark, 'answers.json'), 'utf8')) : null;
const served = new Map();
for (const entry of benchmark?.pages ?? []) {
  served.set(entry.path, await readFile(resolve(options.benchmark, entry.file), 'utf8'));
}
const manifest = benchmark ? { origin: 'https://localhost/', pages: benchmark.pages.map(({ path, template, states }) =>
  ({ path, template, count: 1, ...(states && { states }) })) } : JSON.parse(await readFile(options.pages, 'utf8'));
const origin = new URL(manifest.origin);
if (origin.protocol !== 'https:' || origin.href !== origin.origin + '/') throw new Error('Expected an HTTPS origin without a path or credentials');

function readPages(entries) {
  if (!Array.isArray(entries) || entries.some(entry =>
    typeof entry?.path !== 'string' || !entry.path.startsWith('/') ||
    new URL(entry.path, origin).origin !== origin.origin || typeof entry.template !== 'string' ||
    !Number.isInteger(entry.count) || entry.count < 0)) throw new Error('Invalid pages manifest');
  return entries.map(entry => ({ ...entry, states: entry.states === undefined ? [] : validateStates(entry.states) }));
}

const selfTest = Boolean(options['self-test']);
const pages = selfTest ? [{ path: fixturePath, template: 'fixture', count: 1, states: [] },
  { path: cleanPath, template: 'fixture-clean', count: 1,
    states: [{ name: 'Pointer left on the sort button', steps: [{ click: '#sort-button' }] }] },
  // Moving, flashing and self-reloading pages would disturb the other checks, so only the
  // keyboard, motion and form checks run on them.
  { path: motionPath, template: 'fixture-motion', count: 1, states: [], only: ['keyboard', 'motion', 'forms'] },
  { path: reloadPath, template: 'fixture-reload', count: 1, states: [], only: ['motion'] }] : readPages(manifest.pages);
if (!pages.length) throw new Error('Expected at least one representative page');
const extraStates = !selfTest && options.states ? readPages(JSON.parse(await readFile(options.states, 'utf8')).pages) : [];
const assessments = pages.flatMap((entry, index) => [null, ...entry.states].map((state, stateIndex) => ({
  entry, state, folder: `${index + 1}-${stateIndex}`,
})));
for (const [index, entry] of extraStates.entries()) {
  for (const [stateIndex, state] of entry.states.entries()) {
    assessments.push({ entry, state, folder: `extra-${index + 1}-${stateIndex + 1}` });
  }
}

// Motion, flash and self-navigation readings do not depend on the browser engine, and the six-second
// watch is the slowest check, so the motion family runs in Chromium only (or in the first browser
// asked for when Chromium is not one of them). Every other family runs in each browser.
const motionEngine = requested.includes('chromium') ? 'chromium' : requested[0];
const runsIn = (family, browser) => family !== 'motion' || browser === motionEngine;
// Criteria a family only ever leads on (3.3.3) cannot fail, so the self-test does not expect them to.
const expectedIn = browser => [...new Set(Object.entries(families).filter(([name]) => runsIn(name, browser))
  .flatMap(([, family]) => family.criteria.filter(criterion => !(family.leadOnly ?? []).includes(criterion))))].sort();
const expected = expectedIn(motionEngine);
const startedAt = new Date().toISOString();
const rows = [];
const contrast = [];
const crashes = [];
const coverage = [];
const browserVersions = Object.fromEntries(requested.map(name => [name, null]));
const write = (file, data) => writeFile(join(options.out, file), JSON.stringify(data, null, 2) + '\n');
const reason = error => String(error?.message || error).split('\n')[0];
const desktopName = `${desktop.width}x${desktop.height}`;
const safeFolder = value => value.replace(/[^a-z0-9_.-]+/gi, '-').replace(/^\.+$/, '_') || '_';

function reporter(targetRows, identity, assertLive) {
  return async (criterion, check, detect, viewport = desktopName) => {
    let result = null;
    let evidence;
    try {
      [result, evidence] = await detect();
    } catch (error) {
      assertLive(error);
      evidence = { reason: reason(error) };
    }
    targetRows.push({
      criterion, check, ...identity, viewport,
      result: result === true ? 'pass' : result === false ? 'fail' : 'inconclusive',
      evidence: JSON.stringify(evidence ?? {}),
    });
    return result;
  };
}

function identify(browser, { entry, state }) {
  return { page: entry.path, template: entry.template, browser, state: state?.name ?? null };
}

async function assess(browser, identity, item) {
  const { entry, state, folder } = item;
  const pageRows = [], focusRows = [];
  const timing = {};
  const prefix = join('evidence', safeFolder(entry.template), folder, identity.browser);
  let context;
  let crashed = false;
  let submitOpen = false;
  const assertLive = error => {
    if (crashed || !browser.isConnected() || /(?:page crashed|target crashed|browser has been closed)/i.test(reason(error))) {
      const failure = new Error('crashed', { cause: error });
      failure.crashed = true;
      throw failure;
    }
  };
  const check = reporter(pageRows, identity, assertLive);
  try {
    context = await browser.newContext({
      ignoreHTTPSErrors: true, serviceWorkers: 'block', viewport: desktop,
    });
    context.setDefaultTimeout(1700);
    await context.route('**/*', route => {
      const request = route.request();
      const url = new URL(request.url());
      // A form-error check may post one invalid submission to the local origin, never to an
      // account or administration path; everything else stays read-only.
      const posting = submitOpen && request.method() === 'POST' && !forms.SKIP_PATH.test(url.pathname);
      if (url.origin !== origin.origin || !(['GET', 'HEAD'].includes(request.method()) || posting)) return route.abort();
      if (benchmark) {
        return served.has(url.pathname) && request.resourceType() === 'document'
          ? route.fulfill({ contentType: 'text/html; charset=utf-8', body: served.get(url.pathname) }) : route.abort();
      }
      if (!selfTest) return route.continue();
      if (Object.hasOwn(fixtures, url.pathname) && request.resourceType() === 'document') {
        return route.fulfill({ contentType: 'text/html; charset=utf-8', body: fixtures[url.pathname] });
      }
      return route.abort();
    });
    await context.routeWebSocket('**/*', socket => socket.close());
    await context.addInitScript(observePage);
    await context.addInitScript(() => {
      // Submission is blocked unless the form-error check opens it for one invalid submission.
      document.addEventListener('submit', event => { if (!window.__assessAllowSubmit) event.preventDefault(); }, true);
      const nativeSubmit = HTMLFormElement.prototype.submit;
      HTMLFormElement.prototype.submit = function () { if (window.__assessAllowSubmit) nativeSubmit.call(this); };
      window.__assessOrientationLock = false;
      const lock = screen.orientation?.lock;
      if (lock) {
        screen.orientation.lock = function (...args) {
          window.__assessOrientationLock = true;
          return lock.apply(this, args);
        };
      }
    });
    const page = await context.newPage();
    page.on('crash', () => { crashed = true; });
    if (item.crashControl) {
      await crashFixture(context, page);
      assertLive();
    }
    const reset = async trace => {
      assertLive();
      const go = () => page.goto(new URL(entry.path, origin).href, { waitUntil: 'domcontentloaded', timeout: 12000 });
      // A page that reloads itself can interrupt the next load once; load it again.
      const response = await go().catch(error => {
        if (!/interrupted by another navigation/.test(reason(error))) throw error;
        return go();
      });
      if (!response?.ok()) throw new Error(`Page returned HTTP ${response?.status() ?? 'unknown'}`);
      await page.evaluate(() => document.fonts.ready.then(() => {}));
      if (!selfTest) {
        await page.waitForFunction(() => {
          const root = document.querySelector('main');
          return !root || !/^(Loading(?:\\.{3}|…)?|Loading… please wait)$/i.test(root.innerText.trim());
        }, null, { timeout: 1500 }).catch(error => { if (error.name !== 'TimeoutError') throw error; });
      }
      await replay(page, state, trace);
    };
    await mkdir(join(options.out, prefix), { recursive: true });
    const focusSample = async (sample, focused, blurred) => {
      const id = focusRows.length;
      const crops = [];
      if (sample.ratio !== undefined || sample.result === 'inconclusive') {
        for (const [mode, data] of [['focus', focused], ['blur', blurred]]) {
          const file = join(prefix, `${mode}-${id}.png`);
          await writeFile(join(options.out, file), data);
          crops.push(file);
        }
      }
      focusRows.push({ criterion: '1.4.11', kind: 'focus-outline', threshold: 3, ...sample, crops });
    };

    const save = async (file, data) => {
      const path = join(prefix, file);
      await writeFile(join(options.out, path), data);
      return path;
    };
    const allowSubmit = open => { submitOpen = open; };

    const popupSample = async (popup, technique, index) => {
      const file = join(prefix, `popup-${technique}-${index}.png`);
      await popup.screenshot({ path: join(options.out, file), animations: 'disabled', timeout: 1000 });
      return file;
    };

    for (const [name, family] of Object.entries(families)) {
      if (entry.only && !entry.only.includes(name)) continue;
      if (!runsIn(name, identity.browser)) continue;
      const firstRow = pageRows.length;
      const familyStart = Date.now();
      try {
        // Each family starts at the desktop size: the layout checks leave a phone viewport behind.
        await page.setViewportSize(desktop);
        await reset();
        await page.mouse.move(0, 0);
        await family.run({ page, reset, check, browser: identity.browser, focusSample, popupSample, selfTest,
          scripted: Boolean(state), save, allowSubmit });
        for (const criterion of family.criteria) {
          if (!pageRows.slice(firstRow).some(row => row.criterion === criterion)) {
            await check(criterion, `${name}-coverage`, async () => [null, { reason: 'No applicable element observed' }]);
          }
        }
      } catch (error) {
        assertLive(error);
        for (const criterion of family.criteria) await check(criterion, `${name}-execution`, async () => { throw error; });
      }
      timing[name] = Date.now() - familyStart;
    }

    let sampleRows = [];
    let evidence = 'captured';
    if (entry.only) return { pageRows, evidence: 'not captured (motion fixture)', prefix, sampleRows: [], timing };
    const stateTrace = [];
    try {
      await page.setViewportSize(desktop);
      await reset(stateTrace);
      const captured = await captureEvidence({ page, out: options.out, prefix, reset, desktop, stateTrace });
      sampleRows = captured.rows;
      // 4.1.3: what the scripted state's interaction changed, announced or not (leads only).
      if (state) {
        for (const { check: name, evidence } of status.statusReadings(captured.status, stateTrace)) {
          await check(status.criterion, name, async () => [null, evidence]);
        }
      }
    } catch (error) {
      assertLive(error);
      evidence = reason(error);
      await writeFile(join(options.out, prefix, 'evidence-error.json'), JSON.stringify({ ...identity, reason: evidence, stateTrace }, null, 2) + '\n');
    }
    assertLive();
    return { pageRows, evidence, prefix, sampleRows: [...focusRows, ...sampleRows], timing };
  } catch (error) {
    assertLive(error);
    throw error;
  } finally {
    await context?.close().catch(() => {});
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
const proxy = await localProxy(origin, selfTest || Boolean(benchmark));
try {
  const queues = requested.flatMap(name => {
    const items = selfTest && name === 'chromium' ? [...assessments, {
      entry: { path: fixturePath, template: 'fixture-crash' }, state: { name: 'Synthetic renderer crash' },
      folder: 'crash', crashControl: true,
    }] : assessments;
    const cursor = items.values();
    return Array.from({ length: Math.min(jobs, items.length) }, () => ({ name, cursor }));
  });
  await Promise.all(queues.map(async ({ name, cursor }) => {
    let browser;
    try {
      // An explicit next() lets workers share a cursor without one worker closing it.
      for (let next = cursor.next(); !next.done; next = cursor.next()) {
        const item = next.value;
        const identity = identify(name, item);
        for (let attempt = 1; attempt <= 2; attempt++) {
          try {
            if (!browser?.isConnected()) browser = await launch(name, proxy);
            browserVersions[name] = browser.version();
            const result = await assess(browser, identity, item);
            rows.push(...result.pageRows);
            for (const row of result.sampleRows) contrast.push({ ...identity, ...row });
            coverage.push({ ...identity, attempt, evidence: result.evidence, folder: result.prefix, timing: result.timing });
            console.log(`${name} ${identity.page} ${identity.state ?? 'baseline'}: ${result.evidence}`);
            break;
          } catch (error) {
            if (error.crashed) {
              crashes.push({ ...identity, attempt, result: attempt === 1 ? 'retry' : 'inconclusive', reason: 'crashed' });
              console.log(`${name} ${identity.page} ${identity.state ?? 'baseline'}: crashed (attempt ${attempt})`);
              if (attempt === 1) continue;
            }
            const result = reason(error);
            coverage.push({ ...identity, attempt, evidence: result });
            for (const criterion of expectedIn(name)) {
              rows.push({ ...identity, criterion, check: 'page-execution', viewport: desktopName,
                result: 'inconclusive', evidence: JSON.stringify({ reason: result }) });
            }
            break;
          }
        }
      }
    } finally {
      await browser?.close().catch(() => {});
    }
  }));
} finally {
  await proxy.close();
}

rows.sort((a, b) => a.browser.localeCompare(b.browser) || a.page.localeCompare(b.page));
const groups = new Map();
for (const row of contrast) {
  const key = JSON.stringify([row.criterion, row.kind ?? 'text', row.selector, row.foreground ?? null, row.background ?? null]);
  if (!groups.has(key)) groups.set(key, []);
  groups.get(key).push(row);
}
await write('checks.json', rows);
await write('contrast.json', {
  groups: [...groups.values()].map(samples => {
    const { criterion, kind = 'text', selector, foreground = null, background = null } = samples[0];
    return { criterion, kind, selector, foreground, background, samples };
  }),
});
await write('run-meta.json', {
  playwright: require('playwright/package.json').version,
  browsers: browserVersions, motionEngine, origin: origin.origin, pages, extraStates, coverage, crashes, startedAt,
  endedAt: new Date().toISOString(), args,
});
if (selfTest) {
  const negativeChecks = ['keyboard-widget-activation', 'double-root-font-size',
    'narrow-reflow', 'visible-label-in-name', 'printable-key-context', 'tab-stop-order',
    'tab-traversal-exit', 'form-control-label', 'focus-pixel-difference', 'hover-popup-behavior',
    'focus-lost-to-body', 'auto-moving-content', 'flash-threshold', 'self-navigation', 'form-error-text'];
  const motionChecks = ['auto-moving-content', 'flash-threshold', 'self-navigation'];
  const missing = requested.flatMap(browser => {
    const failures = rows.filter(row => row.browser === browser && row.result === 'fail' &&
      [fixturePath, motionPath, reloadPath].includes(row.page));
    // Positive controls on the clean page: a delayed focus move, an off-screen field reached by
    // Shift+Tab and the top of the document are not traps or changes of context.
    const clean = rows.filter(row => row.browser === browser && row.page === cleanPath);
    const falseAlarms = clean.filter(row => row.result === 'fail' && ['tab-focus-preserves-context',
      'direct-focus-preserves-context', 'tab-traversal-exit', 'native-tab-traversal',
      'keyboard-widget-activation', 'input-change-preserves-context'].includes(row.check));
    // An animated accordion is read once it settles, and a same-document address change is not navigation.
    const settledWidget = ['animated-accordion', 'focus-card'].every(element => clean.some(row =>
      row.check === 'keyboard-widget-activation' && row.result === 'pass' && JSON.parse(row.evidence).element === element));
    const sameDocument = clean.some(row => row.check === 'input-change-preserves-context' && row.result === 'pass' &&
      JSON.parse(row.evidence).addressChanged) && clean.some(row => row.check === 'input-change-preserves-context' &&
      row.result === 'pass' && JSON.parse(row.evidence).replaced);
    // A focus ring drawn once a card has animated open, and a hover style left by the pointer, are
    // read after the pointer moves away and the element settles, so neither is a missing indicator.
    const settledFocus = ['Learn more about parking', 'Sort by name'].every(text => clean.some(row =>
      row.check === 'focus-pixel-difference' && JSON.parse(row.evidence).text === text) && !clean.some(row =>
      row.check === 'focus-pixel-difference' && row.result === 'fail' && JSON.parse(row.evidence).text === text));
    const linksReached = clean.some(row => row.check === 'tab-stop-order' && JSON.parse(row.evidence).tag === 'A');
    // Missing Space is a lead under 4.1.2, never a failure.
    const spaceLead = rows.some(row => row.browser === browser && row.check === 'keyboard-button-space' &&
      row.result === 'inconclusive' && JSON.parse(row.evidence).spaceOnly) &&
      !rows.some(row => row.check === 'keyboard-button-space' && row.result === 'fail');
    // A delayed focus move is traced back to the element that caused it.
    const deferredCause = failures.some(row => row.check === 'tab-focus-preserves-context' &&
      JSON.parse(row.evidence).deferred && JSON.parse(row.evidence).expected?.text === 'Delayed focus move');
    const missingCriteria = expectedIn(browser).filter(criterion => !failures.some(row => row.criterion === criterion));
    const missingChecks = negativeChecks.filter(check => (runsIn('motion', browser) || !motionChecks.includes(check)) &&
      !failures.some(row => row.check === check));
    const sampleFailures = contrast.filter(row => row.browser === browser && row.result === 'fail');
    const missingContrast = ['text', 'control-border', 'focus-outline'].filter(kind =>
      !sampleFailures.some(row => (row.kind ?? 'text') === kind));
    const stableText = contrast.some(row => row.browser === browser && row.criterion === '1.4.3' &&
      row.text === 'Negative control' && row.result === 'pass');
    const normalizedLabel = rows.some(row => row.browser === browser && row.check === 'visible-label-in-name' &&
      row.result === 'pass' && row.evidence.includes('Search, Massport'));
    const crashRetry = browser !== 'chromium' ||
      crashes.some(row => row.state === 'Synthetic renderer crash' && row.attempt === 1 && row.result === 'retry') &&
      crashes.some(row => row.state === 'Synthetic renderer crash' && row.attempt === 2 && row.result === 'inconclusive');
    return [...missingCriteria, ...missingChecks, ...missingContrast, ...(normalizedLabel ? [] : ['normalized-label']),
      ...falseAlarms.map(row => `false-alarm-${row.check}`), ...(linksReached ? [] : ['links-in-tab-order']),
      ...(spaceLead ? [] : ['space-lead']), ...(deferredCause ? [] : ['deferred-cause']),
      ...(settledWidget ? [] : ['settled-widget']), ...(settledFocus ? [] : ['settled-focus-crop']), ...(sameDocument ? [] : ['same-document-filter']),
      ...(crashRetry ? [] : ['renderer-crash-retry']), ...(stableText ? [] : ['stable-text-contrast'])]
      .map(item => `${browser}:${item}`);
  });
  await write('negative-control.json', { expected, motionEngine, negativeChecks, missing, passed: !missing.length });
  console.log(missing.length ? `Self-test failed: ${missing.join(', ')}` : 'Self-test passed');
  if (missing.length) process.exitCode = 1;
}
