import { mkdir, writeFile } from 'node:fs/promises';
import { join } from 'node:path';
import { bounds, crop, pixel } from './pixels.mjs';
import { captureContrast } from './contrast.mjs';

export function observePage() {
  // `step` is the scripted state step in progress (0 while the page loads), set by states.mjs, so a
  // change can be tied to the interaction that came before it. `silent` holds text that appeared
  // after a step outside any live region: a result or message a screen reader would not announce.
  const observation = { timers: [], liveChanges: [], seen: new Set(), step: 0, silent: [], silentSeen: new Set() };
  window.__assessEvidence = observation;
  for (const method of ['setTimeout', 'setInterval']) {
    const native = window[method];
    window[method] = function (callback, delay, ...args) {
      if ((method === 'setInterval' || Number(delay) >= 1000) && observation.timers.length < 100) {
        observation.timers.push({ method, delay: Number(delay),
          caller: new Error().stack?.split('\n').slice(2, 5).map(line => line.trim()) });
      }
      return native.call(this, callback, delay, ...args);
    };
  }
  const liveSelector = '[aria-live], [role=status], [role=alert], [role=log]';
  new MutationObserver(records => {
    // A node removed and added again in one batch was moved (a re-sorted list), not new text.
    const moved = new Set(records.flatMap(record => [...record.removedNodes]));
    for (const record of records) {
      const parent = record.target.nodeType === 1 ? record.target : record.target.parentElement;
      const regions = [parent?.closest(liveSelector), ...[...record.addedNodes].flatMap(node =>
        node.nodeType === 1 ? [node.matches(liveSelector) ? node : null, ...node.querySelectorAll(liveSelector)] : [])];
      for (const node of new Set(regions.filter(Boolean))) {
        const change = { role: node.getAttribute('role'), live: node.getAttribute('aria-live'),
          text: node.textContent.trim().slice(0, 500), time: Math.round(performance.now()), step: observation.step };
        const key = [change.role, change.live, change.text].join(':');
        if (observation.seen.has(key) || observation.liveChanges.length >= 200) continue;
        observation.seen.add(key);
        observation.liveChanges.push(change);
      }
      if (!observation.step || observation.silent.length >= 100) continue;
      const added = record.type === 'characterData' ? [record.target] : [...record.addedNodes];
      for (const node of added) {
        const element = node.nodeType === 1 ? node : node.nodeType === 3 ? node.parentElement : null;
        if (!element || moved.has(node) || element.closest(liveSelector + ', script, style, noscript, select, option, [hidden], [aria-hidden=true]')) continue;
        const text = element.textContent.trim().replace(/\s+/g, ' ').slice(0, 200);
        const key = text.toLowerCase();
        if (text.length < 3 || observation.silentSeen.has(key)) continue;
        observation.silentSeen.add(key);
        observation.silent.push({ node: element, text, step: observation.step, time: Math.round(performance.now()) });
      }
    }
  }).observe(document, { subtree: true, childList: true, characterData: true });
}

export async function liveStatus(page) {
  return page.evaluate(() => ({
    regions: [...document.querySelectorAll('[aria-live],[role=status],[role=alert],[role=log]')].map(node => ({
      role: node.getAttribute('role'), live: node.getAttribute('aria-live'), atomic: node.getAttribute('aria-atomic'),
      text: node.textContent.trim(),
    })),
    changes: window.__assessEvidence.liveChanges,
    silent: window.__assessEvidence.silent.map(({ node, text, step, time }) => ({
      text, step, time, tag: node.localName, id: node.id, role: node.getAttribute('role'),
      visible: node.isConnected && node.checkVisibility({ visibilityProperty: true, opacityProperty: true }) &&
        node.getClientRects().length > 0,
    })),
    selects: [...document.querySelectorAll('select')].map(node => ({
      id: node.id, name: node.name, value: node.value, option: node.selectedOptions[0]?.textContent.trim(),
    })),
    active: document.activeElement?.outerHTML.split('>')[0] + '>',
  }));
}

function inventory() {
  const text = node => node?.innerText?.trim() || node?.textContent?.trim() || '';
  const nodes = selector => [...document.querySelectorAll(selector)];
  const visible = node => node.checkVisibility({ visibilityProperty: true, opacityProperty: true });
  const box = node => {
    const rect = node.getBoundingClientRect();
    return { x: rect.x + scrollX, y: rect.y + scrollY, width: rect.width, height: rect.height };
  };
  const name = node => node.getAttribute('aria-labelledby')?.split(/\s+/)
    .map(id => text(document.getElementById(id))).join(' ') || node.getAttribute('aria-label') ||
    node.getAttribute('alt') || text(node.querySelector('title')) || node.title || '';
  const ref = node => ({ tag: node.localName, id: node.id, classes: [...node.classList], text: text(node).slice(0, 500) });
  const applicable = selector => nodes(selector).filter(visible);
  const links = applicable('a[href],[role=link]').map(node => {
    const context = node.closest('p,li,td,dd,article,nav') || node.parentElement;
    const style = getComputedStyle(node), surround = getComputedStyle(context);
    const inBodyText = context.matches('p,li,td,dd') && text(context) !== text(node) && !node.closest('nav');
    return { ...ref(node), name: name(node), href: node.getAttribute('href'), context: text(context).slice(0, 500),
      possibleColourOnly: inBodyText && style.color !== surround.color && style.textDecorationLine === 'none' &&
        style.fontWeight === surround.fontWeight && style.fontStyle === surround.fontStyle && style.borderBottomStyle === 'none',
      color: style.color, surroundingColor: surround.color };
  });
  const blocks = applicable('main, [role=main]').flatMap(main => [...main.querySelectorAll(
    'section,article,h1,h2,h3,h4,h5,h6,p,ul,ol,table,figure,form,[role=region]')])
    .filter(visible).map((node, domOrder) => ({ ...ref(node), domOrder, box: box(node) }));
  return {
    title: document.title,
    h1: applicable('h1,[role=heading][aria-level="1"]').map(ref),
    headings: applicable('h1,h2,h3,h4,h5,h6,[role=heading]').map(node => ({
      ...ref(node), level: Number(node.getAttribute('aria-level') || node.localName.slice(1)) || null,
    })),
    landmarks: applicable('header,footer,main,nav,aside,section[aria-label],section[aria-labelledby],form[aria-label],form[aria-labelledby],[role]').filter(node =>
      !node.hasAttribute('role') || /^(banner|contentinfo|main|navigation|complementary|search|region|form)$/.test(node.getAttribute('role')))
      .map(node => ({ ...ref(node), name: name(node), role: node.getAttribute('role') })),
    images: nodes('img,svg,[role=img]').map((node, index) => {
      const rect = box(node), alt = node.getAttribute('alt'), label = name(node);
      const source = node.currentSrc || node.getAttribute('src');
      const sizeCandidate = rect.width >= 320 && rect.height >= 80;
      const wordsInDescription = /\b(text|reads|sign|banner|poster|map|infographic|logo|chart|diagram|schedule)\b/i.test([alt, label, source].join(' '));
      const svgText = [...node.querySelectorAll('text,tspan')].map(text).filter(Boolean);
      return { ...ref(node), index, alt, name: label, ariaHidden: Boolean(node.closest('[aria-hidden=true]')),
        source, visible: visible(node), box: rect,
        context: text(node.closest('figure,p,li,article') || node.parentElement).slice(0, 500),
        imageOfTextCandidate: Boolean(svgText.length || sizeCandidate && (wordsInDescription || rect.width / rect.height >= 2.5)),
        svgText, wordsInDescription };
    }),
    tables: applicable('table,[role=table],[role=grid]').map(node => ({
      ...ref(node), caption: text(node.caption), name: name(node),
      rows: [...node.querySelectorAll('tr,[role=row]')].map(row => [...row.querySelectorAll('th,td,[role=cell],[role=columnheader],[role=rowheader]')].map(cell => {
        const explicit = (cell.getAttribute('headers') || '').split(/\s+/).filter(Boolean);
        return { ...ref(cell), scope: cell.getAttribute('scope'), role: cell.getAttribute('role'),
          row: cell.parentElement.rowIndex, column: cell.cellIndex, colSpan: cell.colSpan, rowSpan: cell.rowSpan,
          headers: explicit.map(id => ({ id, text: text(document.getElementById(id)) })),
          inferredScopedHeaders: [...node.querySelectorAll('th[scope]')].filter(header => cell !== header &&
            (header.scope === 'col' && cell.cellIndex === header.cellIndex ||
             header.scope === 'row' && cell.parentElement === header.parentElement)).map(ref) };
      })),
    })),
    lists: applicable('ul,ol,dl,[role=list]').map(node => ({
      ...ref(node), children: [...node.children].map(ref),
    })),
    mainOrder: { blocks, visualOrder: [...blocks].sort((a, b) =>
      Math.abs(a.box.y - b.box.y) < 8 ? a.box.x - b.box.x : a.box.y - b.box.y).map(node => node.domOrder) },
    sensoryInstructions: applicable('p,li,label,legend,small,[role=note]').map(ref).filter(node =>
      /\b(click|press|tap|choose|select|look|find|listen|follow|marked|shown)\b.{0,75}\b(red|blue|green|yellow|orange|purple|left|right|above|below|circle|square|large|small|sound|beep)\b/i.test(node.text)),
    links,
    search: applicable('[role=search],input[type=search],a[href*="/search"]').map(ref),
    sitemap: links.filter(link => /site\s*map/i.test(link.name + ' ' + link.text + ' ' + link.href)),
    navigation: applicable('nav,[role=navigation]').map(node => ({
      ...ref(node), name: name(node),
      links: [...node.querySelectorAll('a[href],[role=link]')].filter(visible).map(link => ({
        text: text(link), name: name(link), href: link.getAttribute('href'),
      })),
    })),
    repeatedComponents: applicable('button,[role=button],input,select,textarea,[role=tab],summary').map(node => ({
      ...ref(node), label: name(node) || (node.labels ? [...node.labels].map(text).join(' ') : '') || text(node),
      role: node.getAttribute('role'), type: node.type,
    })),
    refresh: nodes('meta[http-equiv=refresh i]').map(node => node.content),
    timers: window.__assessEvidence.timers,
    animations: document.getAnimations().filter(animation => animation.effect?.getComputedTiming().endTime > 5000)
      .map(animation => ({ name: animation.animationName, target: animation.effect.target ? ref(animation.effect.target) : null,
        duration: animation.effect.getTiming().duration, infinite: animation.effect.getTiming().iterations === Infinity,
        playState: animation.playState })),
    carousels: applicable('[aria-roledescription=carousel i],[data-bs-ride],.carousel,marquee,blink').map(node => ({
      ...ref(node), ride: node.getAttribute('data-bs-ride'), interval: node.getAttribute('data-bs-interval'),
      pauseControls: [...node.querySelectorAll('button,[role=button]')].filter(control => /pause|stop|play/i.test(name(control) + text(control))).map(ref),
    })),
    pauseControls: applicable('button,[role=button]').filter(node => /pause|stop|play|resume/i.test(name(node) + text(node))).map(ref),
  };
}

function textLikeBands(image, rectangle) {
  if (!rectangle || rectangle.width < 260 || rectangle.height < 75) return [];
  const stride = Math.max(1, Math.ceil(rectangle.width / 300));
  const xEnd = rectangle.x + rectangle.width - stride;
  const yEnd = rectangle.y + rectangle.height;
  const bands = [];
  let start = null;
  let count = 0;
  const lightness = (x, y) => {
    const [r, g, b] = pixel(image, x, y);
    return 0.2126 * r + 0.7152 * g + 0.0722 * b;
  };
  for (let y = rectangle.y; y < yEnd; y += stride) {
    let alternating = 0;
    let previous = 0;
    let lastEdge = 0;
    for (let x = rectangle.x; x < xEnd; x += stride) {
      const delta = lightness(x + stride, y) - lightness(x, y);
      if (Math.abs(delta) < 65) continue;
      const sign = Math.sign(delta);
      if (previous && sign !== previous && x - lastEdge >= stride && x - lastEdge <= 10 * stride) alternating++;
      previous = sign;
      lastEdge = x;
    }
    if (alternating >= 10) {
      if (start === null) start = y;
      count++;
    } else if (start !== null) {
      if (count >= 3 && count <= 24) bands.push({ top: start - rectangle.y, height: count * stride });
      start = null;
      count = 0;
    }
  }
  return bands;
}

async function forms(page, reset) {
  const observations = [];
  const count = await page.locator('form').count();
  for (let index = 0; index < count; index++) {
    await reset();
    const form = page.locator('form').nth(index);
    const before = await form.evaluate(node => {
      window.__assessInvalid = [];
      node.addEventListener('invalid', event => window.__assessInvalid.push({
        field: event.target.id || event.target.name, message: event.target.validationMessage,
      }), true);
      const controls = [...node.elements];
      // Clear user-entered values without changing hidden values or the selected option in required
      // lists with no empty option. Native constraint validation still runs on the synthetic submit.
      for (const element of controls) {
        if (element.disabled) continue;
        if (element.matches('input[type=checkbox],input[type=radio]')) element.checked = false;
        else if (element.matches('textarea,input:not([type=hidden],[type=submit],[type=reset],[type=button],[type=image])')) {
          try { element.value = ''; } catch {}
        } else if (element.matches('select') && [...element.options].some(option => option.value === '')) element.value = '';
      }
      return { id: node.id, action: node.getAttribute('action'), method: node.method,
        focus: document.activeElement?.id || document.activeElement?.tagName,
        errors: [...document.querySelectorAll('[role=alert], .form-item--error-message, .invalid-feedback, [aria-invalid=true]')]
          .filter(element => element.getClientRects().length).map(element => element.innerText?.trim()) };
    });
    let error;
    try {
      await form.evaluate(node => HTMLFormElement.prototype.requestSubmit.call(node));
      await page.waitForTimeout(120);
    } catch (failure) {
      error = String(failure.message).split('\n')[0];
    }
    const after = await form.evaluate(node => ({
      focus: document.activeElement?.id || document.activeElement?.tagName,
      invalidEvents: window.__assessInvalid,
      errors: [...document.querySelectorAll('[role=alert], .form-item--error-message, .invalid-feedback, [aria-invalid=true]')]
        .filter(element => element.getClientRects().length).map(element => element.innerText?.trim()),
      fields: [...node.elements].filter(element => element.matches('input:not([type=hidden]),select,textarea')).map(element => ({
        id: element.id, name: element.name, required: element.required,
        ariaInvalid: element.getAttribute('aria-invalid'), validationMessage: element.validationMessage,
        descriptions: (element.getAttribute('aria-describedby') || '').split(/\s+/).filter(Boolean)
          .map(id => ({ id, text: document.getElementById(id)?.textContent.trim() ?? null })),
      })),
    }));
    observations.push({ index, before, after, error });
  }
  return observations;
}

export async function captureEvidence({ page, out, prefix, reset, desktop, stateTrace }) {
  const folder = join(out, prefix);
  await mkdir(folder, { recursive: true });
  await page.evaluate(() => scrollTo(0, 0));
  const content = await page.evaluate(inventory);
  const status = await liveStatus(page);
  // What the browser exposes to assistive technology, in reading order: the transcript is built from it.
  const aria = await page.locator('body').ariaSnapshot({ timeout: 10000 }).catch(() => null);
  if (aria) await writeFile(join(folder, 'aria-snapshot.txt'), aria + '\n');
  const { rows, screenshot } = await captureContrast(page, folder, prefix);
  const thumbnails = [];
  const images = page.locator('img,svg,[role=img]');
  for (const image of content.images) {
    const rectangle = image.visible && bounds(screenshot, image.box);
    const snapshot = await images.nth(image.index).ariaSnapshot({ timeout: 500 }).catch(() => '');
    const file = `image-${image.index}.png`;
    if (rectangle) await writeFile(join(folder, file), crop(screenshot, rectangle));
    const bands = textLikeBands(screenshot, rectangle);
    thumbnails.push({ ...image, imageOfTextCandidate: image.imageOfTextCandidate || bands.length > 0,
      textLikeBands: bands, accessibleSnapshot: snapshot.split('\n').slice(0, 8).join('\n'),
      crop: rectangle ? join(prefix, file) : null });
  }
  const screenshots = [];
  for (const viewport of [desktop, { width: 320, height: 640 }]) {
    await page.setViewportSize(viewport);
    await page.waitForTimeout(100);
    const file = `page-${viewport.width}.png`;
    await page.screenshot({ path: join(folder, file), fullPage: true, scale: 'css', animations: 'disabled', timeout: 25000 });
    screenshots.push(join(prefix, file));
  }
  await page.setViewportSize(desktop);
  // Changes after the scripted step are read again here, after the screenshots, so an update that
  // arrives a moment after the step is not missed; the forms step below reloads the page.
  const late = await liveStatus(page);
  const finalStatus = { ...status, changes: late.changes, silent: late.silent };
  const validation = await forms(page, reset);
  await writeFile(join(folder, 'evidence.json'), JSON.stringify({
    ...content, images: thumbnails, screenshots, status: finalStatus, stateTrace, forms: validation,
    submitMode: 'Browser native validation and client submit events only; navigation and writes are intercepted',
    hoverFocus: 'See hover and focus observations for this page, engine and state in checks.json',
  }, null, 2) + '\n');
  return { rows, status: finalStatus };
}
