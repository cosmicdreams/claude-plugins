import { decode, distance, pixel, ratio } from '../pixels.mjs';
import { transitional } from './interaction.mjs';

export const criteria = ['2.1.1', '2.1.2', '2.4.3', '2.4.7', '2.4.1', '3.2.1'];
// The check names this family reports; the reproduction step finds a check's family by them.
export const checks = ['first-stop-skip-link', 'tab-focus-preserves-context', 'direct-focus-preserves-context', 'focus-pixel-difference',
  'tab-stop-order', 'focus-lost-to-body', 'focus-order-visual-jump', 'tab-traversal-exit', 'native-tab-traversal', 'tab-cycle-before-end'];

const focus = page => page.evaluate(() => {
  const element = document.activeElement;
  const rect = element.getBoundingClientRect();
  const style = getComputedStyle(element);
  return {
    tag: element.tagName,
    id: element.getAttribute('data-assess-focus'),
    text: element.textContent.trim().slice(0, 70),
    hidden: rect.width <= 1 || rect.height <= 1 ||
      style.opacity === '0' || Boolean(element.closest('[aria-hidden="true"]')) ||
      // Wholly cut off by an ancestor that clips its overflow (a menu collapsed to no height).
      (() => {
        for (let node = element.parentElement; node && node !== document.body; node = node.parentElement) {
          const clip = getComputedStyle(node);
          if (clip.overflowX === 'visible' && clip.overflowY === 'visible') continue;
          const box = node.getBoundingClientRect();
          if (Math.min(rect.right, box.right) - Math.max(rect.left, box.left) <= 1 ||
            Math.min(rect.bottom, box.bottom) - Math.max(rect.top, box.top) <= 1) return true;
        }
        return false;
      })(),
    positive: element.tabIndex > 0,
    // Outside the document or clipped away: a field a person cannot see even after scrolling.
    offscreen: rect.right + scrollX <= 0 || rect.bottom + scrollY <= 0 || style.visibility === 'hidden' ||
      // clip applies only to absolutely positioned boxes; a static "visually-hidden focusable"
      // link that keeps clip: rect(0 0 0 0) on focus is still drawn.
      /absolute|fixed/.test(style.position) && /rect\(0(px)?,? *0(px)?,? *0(px)?,? *0(px)?\)/.test(style.clip) ||
      /inset\(50%\)/.test(style.clipPath),
    // Focus scrolls an element into view; one still beside the viewport (an off-canvas menu moved
    // aside with a transform) is out of sight.
    beside: rect.width > 1 && (rect.left >= innerWidth || rect.right <= 0),
    box: { x: Math.round(rect.x + scrollX), y: Math.round(rect.y + scrollY), width: Math.round(rect.width), height: Math.round(rect.height) },
    role: element.getAttribute('role') || element.localName,
    name: (element.getAttribute('aria-label') || element.innerText || element.value || element.getAttribute('title') || '').trim().replace(/\s+/g, ' ').slice(0, 60),
    region: element.closest('dialog,[role=dialog],[aria-modal=true]') ? 'dialog'
      : element.closest('header,[role=banner]') ? 'header' : element.closest('nav,[role=navigation]') ? 'nav'
        : element.closest('main,[role=main]') ? 'main' : element.closest('footer,[role=contentinfo]') ? 'footer'
          : element.closest('aside,[role=complementary]') ? 'aside' : 'other',
    // Fixed or sticky ancestors move with the scroll, so their document position means nothing.
    pinned: (() => {
      for (let node = element; node && node !== document.body; node = node.parentElement) {
        if (/fixed|sticky/.test(getComputedStyle(node).position)) return true;
      }
      return false;
    })(),
  };
});

// Tabbable, visible elements after (or, going backward, before) the last stop in document order:
// focus that reaches the page body while these remain was dropped, not finished.
const remainingStops = (page, lastId, direction) => page.evaluate(({ lastId, direction }) => {
  const last = document.querySelector(`[data-assess-focus="${lastId}"]`);
  if (!last) return [];
  const want = direction === 'forward' ? Node.DOCUMENT_POSITION_FOLLOWING : Node.DOCUMENT_POSITION_PRECEDING;
  return [...document.querySelectorAll('a[href],button,input,select,textarea,summary,[tabindex]')].filter(node =>
    node.tabIndex === 0 && !node.disabled && !node.matches('input[type=hidden],input[type=radio]') && !node.closest('[inert]') &&
    !last.contains(node) && !node.contains(last) && last.compareDocumentPosition(node) & want &&
    node.checkVisibility({ visibilityProperty: true, opacityProperty: true }) && node.getBoundingClientRect().width > 1)
    .slice(0, 3).map(node => ({ tag: node.tagName, text: node.textContent.trim().slice(0, 70) }));
}, { lastId, direction });

// Consecutive stops where the next sits well above the previous one in the same column, within the
// same page region: a lead for a person, because 2.4.3 is about whether the order keeps its meaning.
// Moves between header, navigation, main and footer, into a dialog, and stops in fixed or sticky
// boxes are expected and skipped.
function visualJumps(stops) {
  const jumps = [];
  for (let index = 1; index < stops.length; index++) {
    const a = stops[index - 1], b = stops[index];
    if (a.pinned || b.pinned || a.region !== b.region || b.region === 'dialog' || !a.box.width || !b.box.width) continue;
    const overlap = Math.min(a.box.x + a.box.width, b.box.x + b.box.width) - Math.max(a.box.x, b.box.x);
    if (overlap <= 0) continue;
    if (b.box.y + b.box.height < a.box.y - 100) {
      jumps.push({ from: a.n, to: b.n, fromName: a.name, toName: b.name, up: a.box.y - b.box.y });
    }
  }
  return jumps;
}

// Numbered boxes drawn over a full-page screenshot, one per stop, then removed.
async function focusOrderOverlay(page, stops, save) {
  await page.evaluate(stops => {
    const layer = document.createElement('div');
    layer.id = '__assess_focus_order';
    layer.style.cssText = `position:absolute;left:0;top:0;width:0;height:0;z-index:2147483647;pointer-events:none`;
    for (const stop of stops) {
      const box = document.createElement('div');
      box.style.cssText = `position:absolute;left:${stop.box.x}px;top:${stop.box.y}px;width:${Math.max(4, stop.box.width)}px;` +
        `height:${Math.max(4, stop.box.height)}px;outline:2px solid ${stop.visibleFocus === 'no' ? '#d00' : '#06c'};`;
      const label = document.createElement('span');
      label.textContent = stop.n;
      label.style.cssText = `position:absolute;left:-2px;top:-18px;font:bold 12px/16px sans-serif;color:#fff;` +
        `background:${stop.visibleFocus === 'no' ? '#d00' : '#06c'};padding:0 4px;border-radius:3px`;
      box.append(label);
      layer.append(box);
    }
    document.body.append(layer);
  }, stops);
  try {
    return await save('page-focus-order.png', await page.screenshot({ fullPage: true, scale: 'css', animations: 'disabled', timeout: 25000 }));
  } finally {
    await page.evaluate(() => document.getElementById('__assess_focus_order')?.remove());
  }
}

// Scripts that run after a delay (an expanding search field, a carousel) can move focus while a
// fast automated traversal is already several stops further on. Before blaming an element, wait for
// the page to settle, focus that element alone and watch it as long as a person would.
const SETTLE = 700;
async function retest(page, target, windows) {
  await page.waitForTimeout(SETTLE);
  const element = page.locator(`[data-assess-focus="${target.id}"]`);
  if (!await element.count()) return { reproduced: false, reason: 'Element no longer present' };
  const url = page.url();
  const open = windows();
  const held = (await focus(page)).id;
  await element.evaluate(node => node.focus());
  // An element that cannot take focus (the document body at the end of a traversal) leaves focus
  // where it was; that is not a move. A synchronous redirect lands somewhere new and still counts.
  const now = (await focus(page)).id;
  if (now !== target.id && now === held) return { reproduced: false, reason: 'Element does not take focus alone' };
  await page.waitForTimeout(SETTLE);
  const after = await focus(page);
  const navigated = url !== page.url() || open !== windows();
  return { reproduced: navigated || after.id !== target.id, navigated, after };
}

// Focus that moved without a page or window change. Only a move that repeats when the element is
// focused alone, and lands somewhere a person can see, counts as a change of context.
async function contextVerdict(page, target, windows, base) {
  const again = await retest(page, target, windows);
  if (again.navigated) return [false, { ...base, retest: again }];
  if (!again.reproduced) {
    return [null, { ...base, retest: again, reason: 'Focus moved only during rapid traversal; focusing this element alone did not move it' }];
  }
  if (again.after.hidden || again.after.offscreen) {
    return [null, { ...base, retest: again, reason: 'Focus moved to a hidden or off-screen field; a focus-order lead (2.4.3), not a change of context' }];
  }
  return [false, { ...base, retest: again }];
}

// A move that the later stop cannot reproduce was caused by an earlier one: a delayed script (an
// expanding search field) moves focus while the traversal is already further on. Many such scripts
// act once, so candidates are focused on a freshly loaded page and halved until one remains; that
// one must then move focus to the same destination when focused alone.
async function deferredCause(page, candidates, destination, windows, fresh) {
  const lands = after => after.tag === destination.tag && after.text === destination.text;
  const triggers = async group => {
    await fresh();
    const url = page.url(), open = windows();
    for (const prior of group) {
      const element = page.locator(`[data-assess-focus="${prior.id}"]`);
      if (await element.evaluateAll((nodes, text) => nodes.length === 1 &&
        nodes[0].textContent.trim().slice(0, 70) === text, prior.text)) await element.evaluate(node => node.focus());
    }
    await page.waitForTimeout(SETTLE);
    return url !== page.url() || open !== windows() || lands(await focus(page));
  };
  let group = candidates;
  if (!group.length || !await triggers(group)) return null;
  while (group.length > 1) {
    const half = group.slice(0, Math.ceil(group.length / 2));
    group = await triggers(half) ? half : group.slice(half.length);
  }
  await fresh();
  const again = await retest(page, group[0], windows);
  return again.navigated || (again.reproduced && lands(again.after)) ? { prior: group[0], again } : null;
}

// A keyboard trap holds focus against both Tab and Shift+Tab. One unchanged stop is not enough:
// headless browsers can stop at the top of the document, and delayed scripts can pull focus back.
async function trapped(page, target, tab) {
  await page.waitForTimeout(SETTLE);
  const element = page.locator(`[data-assess-focus="${target.id}"]`);
  if (!await element.count()) return { trapped: false, reason: 'Element no longer present' };
  const left = {};
  for (const [name, key] of [['forward', tab], ['backward', `Shift+${tab}`]]) {
    await element.evaluate(node => node.focus());
    await page.keyboard.press(key);
    await page.waitForTimeout(150);
    left[name] = (await focus(page)).id !== target.id;
  }
  return { trapped: !left.forward && !left.backward, left };
}

// A focus crop taken while a pointer rests on the element shows its hover style in both crops, and
// one taken while it or an ancestor is still animating (a card panel growing by script) can show
// nothing at all. Park the pointer away from the element, then wait, within 2.5 s, until no
// transition class or finite animation runs on the element or its ancestors and their boxes,
// opacity and transforms hold still between polls, as the widget checks wait before reading state.
async function settleFocus(page, element) {
  const box = await element.boundingBox();
  const { width, height } = page.viewportSize();
  const outside = ([x, y]) => !box || x < box.x - 8 || x > box.x + box.width + 8 || y < box.y - 8 || y > box.y + box.height + 8;
  const [x, y] = [[0, 0], [width - 1, height - 1], [width - 1, 0], [0, height - 1]].find(outside) ?? [0, 0];
  await page.mouse.move(x, y);
  return element.evaluate((node, { busyClasses, cap }) => new Promise(resolve => {
    const chain = [];
    for (let item = node; item; item = item.parentElement) chain.push(item);
    const read = () => JSON.stringify(chain.map(item => {
      const style = getComputedStyle(item);
      if (item !== node && style.overflow === 'visible' && style.opacity === '1' && style.transform === 'none') return 0;
      const rect = item.getBoundingClientRect();
      return [rect.x, rect.y, rect.width, rect.height, style.opacity, style.transform, style.visibility];
    }));
    const busy = () => chain.some(item => item.matches(busyClasses)) || document.getAnimations().some(animation =>
      animation.playState === 'running' && Number.isFinite(animation.effect?.getComputedTiming().endTime) &&
      animation.effect.target instanceof Element && animation.effect.target.contains(node));
    const end = performance.now() + cap;
    let last = read(), calm = 0;
    const poll = () => {
      const now = read();
      calm = now === last && !busy() ? calm + 1 : 0;
      last = now;
      if (calm >= 2) resolve(true);
      else if (performance.now() > end) resolve(false);
      else setTimeout(poll, 25);
    };
    setTimeout(poll, 25);
  }), { busyClasses: transitional, cap: 2500 });
}

async function pixels(page, element, focusSample) {
  await element.scrollIntoViewIfNeeded();
  const settled = await settleFocus(page, element);
  const box = await element.boundingBox();
  if (!box) throw new Error('Focused element has no screenshot bounds');
  const viewport = page.viewportSize();
  const x = Math.max(0, Math.floor(box.x - 6));
  const y = Math.max(0, Math.floor(box.y - 6));
  const width = Math.min(viewport.width, Math.ceil(box.x + box.width + 6)) - x;
  const height = Math.min(viewport.height, Math.ceil(box.y + box.height + 6)) - y;
  if (width < 2 || height < 2) throw new Error('Focused element is outside the screenshot area');
  const options = { clip: { x, y, width, height }, animations: 'disabled', caret: 'hide' };
  const outline = await element.evaluate(node => {
    const style = getComputedStyle(node);
    return { color: /^rgba?\(/.test(style.outlineColor) ? style.outlineColor.match(/[\d.]+/g).slice(0, 3).map(Number) : [],
      style: style.outlineStyle, width: parseFloat(style.outlineWidth), selector: node.localName + [...node.classList].slice(0, 4).map(name => '.' + name).join(''),
      text: node.innerText?.trim().slice(0, 100), id: node.id,
      borders: ['Top', 'Right', 'Bottom', 'Left'].filter(side => parseFloat(style['border' + side + 'Width']) > 0)
        .map(side => style['border' + side + 'Color']).filter(color => /^rgba?\(/.test(color))
        .map(color => color.match(/[\d.]+/g).slice(0, 3).map(Number)) };
  });
  const before = await page.screenshot(options);
  await element.evaluate(node => node.blur());
  try {
    const after = await page.screenshot(options);
    const changed = !before.equals(after);
    if (focusSample) {
      let worst;
      if (changed && outline.style !== 'none' && outline.width > 0 && outline.color.length === 3) {
        const focused = decode(before), blurred = decode(after);
        const left = box.x - x, top = box.y - y;
        for (let py = 0; py < focused.height; py++) {
          for (let px = 0; px < focused.width; px++) {
            if (px >= left && px < left + box.width && py >= top && py < top + box.height) continue;
            const drawn = pixel(focused, px, py), behind = pixel(blurred, px, py);
            if (distance(drawn, outline.color) > 6 || distance(drawn, behind) < 2) continue;
            // A ring painted over the element's own border (Chromium's default ring, at a rounded
            // box edge) is read against the background beside the element, not that border.
            const edge = px < left + 2 && px >= left - 2 || px >= left + box.width - 2 && px < left + box.width + 2 ||
              py < top + 2 && py >= top - 2 || py >= top + box.height - 2 && py < top + box.height + 2;
            if (edge && outline.borders.some(color => distance(behind, color) <= 8)) continue;
            const contrast = ratio(drawn, behind);
            if (!worst || contrast < worst.ratio) worst = { ratio: contrast, foreground: drawn, background: behind };
          }
        }
      }
      await focusSample({ ...outline, ...worst, result: worst ? worst.ratio >= 3 ? 'pass' : 'fail' : 'inconclusive',
        reason: worst ? 'Painted outline against unfocused background; review whether it is author supplied'
          : 'No isolatable outline; review shadow, border, and native focus indicators' }, before, after);
    }
    return { changed, settled };
  } finally {
    await element.focus();
  }
}

export async function run({ page, check, browser, reset, focusSample, selfTest, scripted, save }) {
  const tab = browser === 'webkit' ? 'Alt+Tab' : 'Tab';
  const windows = () => page.context().pages().length;
  const mark = () => page.evaluate(() => {
    document.querySelectorAll('*').forEach((element, index) => {
      element.setAttribute('data-assess-focus', index);
    });
  });

  await mark();
  // Capture the first native stop before modifying focus or scrolling.
  // A skip link is a first stop that names what it skips or points at the main content. Another
  // in-page link at the top (a "Notes" anchor) is not a skip link, so it neither fails nor passes:
  // a missing skip link is not a failure on its own, because landmarks and headings also bypass blocks.
  if (!scripted) await check('2.4.1', 'first-stop-skip-link', async () => {
    await page.keyboard.press(tab);
    const target = await page.evaluate(() => {
      const landmarks = document.querySelectorAll('main, [role=main], nav, [role=navigation]').length;
      const link = document.activeElement;
      if (!link.matches('a[href]')) return { landmarks };
      const url = new URL(link.href);
      if (!url.hash || url.href.split('#')[0] !== location.href.split('#')[0]) return { landmarks };
      const id = decodeURIComponent(url.hash.slice(1));
      const element = document.getElementById(id);
      const text = link.textContent.trim().slice(0, 70);
      const skip = /\b(skip|jump|bypass)\b|main content|^content$/i.test(text) ||
        Boolean(element?.matches('main, [role=main]') || element?.querySelector('main, [role=main]'));
      const follows = Boolean(element) && !(link.compareDocumentPosition(element) & Node.DOCUMENT_POSITION_PRECEDING);
      return { landmarks, id, text, skip, follows };
    });
    const lead = { landmarks: target.landmarks, reason: target.landmarks
      ? 'No skip link at the first stop; landmarks are present and may bypass repeated blocks'
      : 'No skip link at the first stop. Other bypass mechanisms may exist.' };
    if (!target.id || !target.skip) {
      return [selfTest ? false : null, { ...lead, ...(target.id && { firstStop: target.text, target: target.id }) }];
    }
    if (!target.follows) return [false, { target: target.id, text: target.text, reason: 'The skip link points at no following element' }];
    await page.keyboard.press('Enter');
    // Focus on the target, or the next Tab landing inside or after it (a target that cannot take
    // focus still moves the sequential focus starting point), both bypass the blocks before it.
    const landed = id => {
      const element = document.getElementById(id), active = document.activeElement;
      return element === active || element.contains(active);
    };
    if (await page.evaluate(landed, target.id)) return [true, { target: target.id, text: target.text }];
    await page.keyboard.press(tab);
    const next = await page.evaluate(id => {
      const element = document.getElementById(id), active = document.activeElement;
      return active !== document.body && (element.contains(active) ||
        Boolean(element.compareDocumentPosition(active) & Node.DOCUMENT_POSITION_FOLLOWING));
    }, target.id);
    return [next, { target: target.id, text: target.text, nextTabAfterTarget: next }];
  });

  let firstForward;
  let recent = [];
  // Focus moves a later stop could not reproduce; traced to their cause after traversal.
  const suspects = [];
  const blame = (checked, moved, direction) => {
    if (checked.id === null || moved.id === null || checked.id === moved.id) return;
    const candidates = recent.filter(stop => stop.id !== checked.id).slice(-16);
    const key = candidates.map(stop => stop.id).join() + '>' + moved.id;
    if (candidates.length && !suspects.some(suspect => suspect.key === key)) suspects.push({ key, candidates, moved, direction });
  };
  for (const direction of ['forward', 'backward']) {
    await reset();
    await mark();
    const seen = new Set();
    let complete = false;
    let trap;
    let stuck;
    let loop;
    let links = 0;
    let lost;
    const stops = [];
    recent = [];
    const key = direction === 'forward' ? tab : `Shift+${tab}`;
    for (let step = 0; step < 100; step++) {
      const before = await focus(page);
      const url = page.url();
      const openWindows = windows();
      await page.keyboard.press(key);
      const expected = await focus(page);
      await page.waitForTimeout(40);
      let active = await focus(page);
      const navigated = url !== page.url() || openWindows !== windows();
      if (expected.id !== null || navigated || expected.id !== active.id) {
        const moved = active;
        const verdict = await check('3.2.1', 'tab-focus-preserves-context', async () => {
          if (navigated) return [false, { direction, expected, active }];
          if (expected.id === active.id) return [true, { direction, expected, active }];
          if (expected.id === null) return [null, { direction, expected, active, reason: 'The element Tab reached cannot be identified' }];
          return contextVerdict(page, expected, windows, { direction, expected, active });
        });
        if (verdict === null) blame(expected, moved, direction);
        // Continue from wherever focus is now: the retest refocuses the element it checked.
        if (!navigated && expected.id !== active.id) active = await focus(page);
      }
      if (url !== page.url()) break;
      if (['BODY', 'HTML'].includes(active.tag)) {
        // Focus on the body with tabbable content still ahead was dropped mid-page.
        const remaining = recent.length ? await remainingStops(page, recent.at(-1).id, direction) : [];
        if (remaining.length) lost = { after: recent.at(-1), remaining };
        else complete = true;
        break;
      }
      if (before.id === active.id && active.id !== null) {
        const held = await trapped(page, active, tab);
        if (held.trapped) trap = active;
        else {
          stuck = { ...active, ...held };
          // Headless Firefox and WebKit can stop at the first element when Shift+Tab reaches the
          // top of the document. Focus leaves it with Tab, so backward traversal is complete.
          if (direction === 'backward' && active.id === firstForward && held.left.forward) complete = true;
        }
        break;
      }
      if (seen.has(active.id)) {
        // Focus cycles back to an earlier stop before reaching the end of the page. That is a
        // focus-order defect and leaves later content unreachable by Tab, but focus still moves,
        // so it is not by itself a keyboard trap (2.1.2 requires focus that cannot move away).
        loop = { from: before, to: active };
        break;
      }
      seen.add(active.id);
      recent.push(active);
      if (direction === 'forward' && firstForward === undefined) firstForward = active.id;
      if (active.tag === 'A') links++;
      // A panel that grows open on focus clips its link at first: read a hidden stop again once
      // the page has settled.
      if (active.hidden) {
        await page.waitForTimeout(SETTLE);
        const again = await focus(page);
        if (again.id === active.id) active = again;
      }
      // Hidden, zero-size or clipped away fails. Off-screen (moved aside, as an expanding search
      // field or an off-canvas menu is) is a lead: it may be shown by a script a person can see.
      const unseen = active.hidden || active.offscreen || active.beside;
      await check('2.4.3', 'tab-stop-order', async () => [
        active.hidden ? false : unseen || active.positive ? null : true,
        { direction, ...active, ...(active.hidden ? { reason: 'Focus landed on an element that is hidden, zero-size or clipped away' }
          : unseen ? { reason: 'Focus landed on an element outside the page or beside the viewport; check whether it is shown' }
            : active.positive && { reason: 'Review positive tab order in context' }) },
      ]);
      const stop = { n: stops.length + 1, domIndex: Number(active.id), role: active.role, name: active.name || active.text,
        box: active.box, region: active.region, pinned: active.pinned, hidden: Boolean(unseen), visibleFocus: 'not read' };
      stops.push(stop);
      if (active.tag === 'IFRAME' || active.id === null) {
        // The top document cannot identify individual stops inside a frame or shadow root.
        break;
      }

      const element = page.locator(`[data-assess-focus="${active.id}"]`);
      if (direction === 'forward') {
        let redirected;
        const direct = await check('3.2.1', 'direct-focus-preserves-context', async () => {
          // Re-focusing after a blur also detects synchronous focus redirection.
          await element.evaluate(node => node.blur());
          const previousUrl = page.url();
          const previousWindows = windows();
          await element.focus();
          await page.waitForTimeout(40);
          const after = await focus(page);
          redirected = after;
          if (previousUrl !== page.url() || previousWindows !== windows()) return [false, { element: active, after }];
          if (after.id === active.id) return [true, { element: active, after }];
          return contextVerdict(page, active, windows, { element: active, after });
        });
        if (direct === null && redirected) blame(active, redirected, direction);
        await check('2.4.7', 'focus-pixel-difference', async () => {
          const { changed, settled } = await pixels(page, element, focusSample);
          stop.visibleFocus = changed ? 'yes' : settled ? 'no' : 'unknown';
          // Unchanged crops of an element that never stopped moving prove nothing about focus.
          return [changed || (settled ? false : null),
            settled ? active : { ...active, reason: 'The element or an ancestor was still animating after 2.5 s' }];
        });
      }
    }
    // trap: neither Tab nor Shift+Tab leaves the element -> 2.1.2 fail, and only 2.1.2: one
    // defect is one finding. loop: focus cycled -> a 2.4.3 lead, and 2.1.1/2.1.2 undecided
    // (null) because later content may still be reachable another way.
    // WebKit's plain Tab skips links; Alt+Tab includes them. If a complete WebKit traversal
    // reached no link on a page with visible links, it proves nothing about links, so it cannot
    // pass. A trap held against both keys stands either way.
    const missedLinks = browser === 'webkit' && complete && !links && await page.locator('a[href]').evaluateAll(nodes =>
      nodes.some(node => node.checkVisibility({ visibilityProperty: true, opacityProperty: true })));
    const linkNote = missedLinks ? { reason: 'WebKit traversal reached no links on a page with visible links' } : {};
    const passed = complete && !missedLinks;
    if (lost || complete) await check('2.4.3', 'focus-lost-to-body', async () => [lost ? false : true, lost
      ? { direction, element: { tag: lost.after.tag, text: lost.after.text }, after: lost.after, remaining: lost.remaining,
        reason: 'Focus fell to the page body before reaching the rest of the page; the next stops were never reached' }
      : { direction, stops: seen.size }]);
    if (direction === 'forward' && stops.length && save) {
      const jumps = visualJumps(stops);
      const overlay = await focusOrderOverlay(page, stops, save).catch(() => null);
      const map = await save('focus-order.json', Buffer.from(JSON.stringify({ direction, complete, lost: lost ?? null, overlay, jumps, stops }, null, 2) + '\n'));
      if (jumps.length) await check('2.4.3', 'focus-order-visual-jump', async () => [null, { direction, jumps: jumps.slice(0, 5),
        map, overlay, reason: 'Focus moves well up the page within one region; a person decides whether the order keeps its meaning' }]);
    }
    await check('2.1.2', 'tab-traversal-exit', async () => [trap ? false : passed ? true : null,
      { direction, stops: seen.size, trap, stuck, loop, ...linkNote }]);
    await check('2.1.1', 'native-tab-traversal', async () => [passed ? true : null,
      { direction, stops: seen.size, trap, stuck, loop, ...linkNote }]);
    if (loop) await check('2.4.3', 'tab-cycle-before-end', async () => [null,
      { direction, stops: seen.size, loop, reason: 'Native traversal may wrap without focusing the body' }]);
  }
  const fresh = async () => { await reset(); await mark(); };
  const blamed = new Set(), explained = new Set();
  for (const { candidates, moved, direction } of suspects.slice(0, 4)) {
    if (explained.has(`${moved.tag}:${moved.text}`) || candidates.every(stop => blamed.has(stop.id))) continue;
    const cause = await deferredCause(page, candidates.filter(stop => !blamed.has(stop.id)), moved, windows, fresh)
      .catch(error => { if (selfTest) throw error; return null; });
    if (!cause) continue;
    blamed.add(cause.prior.id);
    explained.add(`${moved.tag}:${moved.text}`);
    const { prior, again } = cause;
    const unseen = again.after.hidden || again.after.offscreen;
    await check('3.2.1', 'tab-focus-preserves-context', async () => [
      again.navigated ? false : unseen ? null : false,
      { direction, expected: prior, active: again.after, deferred: true, retest: again,
        reason: unseen
          ? 'Focusing this element alone moved focus to a hidden or off-screen field after a delay; a focus-order lead (2.4.3)'
          : 'Focusing this element alone on a fresh page moved focus after a delay; found while checking a later stop' },
    ]);
  }
}
