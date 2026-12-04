import { decode, distance, pixel, ratio } from '../pixels.mjs';

export const criteria = ['2.1.1', '2.1.2', '2.4.3', '2.4.7', '2.4.1', '3.2.1'];

const focus = page => page.evaluate(() => {
  const element = document.activeElement;
  const rect = element.getBoundingClientRect();
  return {
    tag: element.tagName,
    id: element.getAttribute('data-assess-focus'),
    text: element.textContent.trim().slice(0, 70),
    hidden: rect.width <= 1 || rect.height <= 1 ||
      getComputedStyle(element).opacity === '0' || Boolean(element.closest('[aria-hidden="true"]')),
    positive: element.tabIndex > 0,
  };
});

async function pixels(page, element, focusSample) {
  await element.scrollIntoViewIfNeeded();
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
      text: node.innerText?.trim().slice(0, 100), id: node.id };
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
            const contrast = ratio(drawn, behind);
            if (!worst || contrast < worst.ratio) worst = { ratio: contrast, foreground: drawn, background: behind };
          }
        }
      }
      await focusSample({ ...outline, ...worst, result: worst ? worst.ratio >= 3 ? 'pass' : 'fail' : 'inconclusive',
        reason: worst ? 'Painted outline against unfocused background; review whether it is author supplied'
          : 'No isolatable outline; review shadow, border, and native focus indicators' }, before, after);
    }
    return changed;
  } finally {
    await element.focus();
  }
}

export async function run({ page, check, browser, reset, focusSample, selfTest, scripted }) {
  const tab = browser === 'webkit' ? 'Alt+Tab' : 'Tab';
  const windows = () => page.context().pages().length;
  const mark = () => page.evaluate(() => {
    document.querySelectorAll('*').forEach((element, index) => {
      element.setAttribute('data-assess-focus', index);
    });
  });

  await mark();
  // Capture the first native stop before modifying focus or scrolling.
  if (!scripted) await check('2.4.1', 'first-stop-skip-link', async () => {
    await page.keyboard.press(tab);
    const target = await page.evaluate(() => {
      const link = document.activeElement;
      if (!link.matches('a[href]')) return null;
      const url = new URL(link.href);
      if (!url.hash || url.href.split('#')[0] !== location.href.split('#')[0]) return null;
      const id = decodeURIComponent(url.hash.slice(1));
      const element = document.getElementById(id);
      return element && !(link.compareDocumentPosition(element) & Node.DOCUMENT_POSITION_PRECEDING) ? id : null;
    });
    if (!target) return [selfTest ? false : null,
      { reason: 'First stop has no following same-page link target. Other bypass mechanisms may exist.' }];
    await page.keyboard.press('Enter');
    return [await page.evaluate(id => document.activeElement.id === id, target), { target }];
  });

  for (const direction of ['forward', 'backward']) {
    await reset();
    await mark();
    const seen = new Set();
    let complete = false;
    let trap;
    let loop;
    const key = direction === 'forward' ? tab : `Shift+${tab}`;
    for (let step = 0; step < 100; step++) {
      const before = await focus(page);
      const url = page.url();
      const openWindows = windows();
      await page.keyboard.press(key);
      const expected = await focus(page);
      await page.waitForTimeout(40);
      const active = await focus(page);
      const changed = url !== page.url() || openWindows !== windows() || expected.id !== active.id;
      if (expected.id !== null || changed) {
        await check('3.2.1', 'tab-focus-preserves-context', async () => [!changed, { direction, expected, active }]);
      }
      if (url !== page.url()) break;
      if (['BODY', 'HTML'].includes(active.tag)) {
        complete = true;
        break;
      }
      if (before.id === active.id && active.id !== null) {
        trap = active;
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
      await check('2.4.3', 'tab-stop-order', async () => [
        active.hidden ? false : active.positive ? null : true,
        { direction, ...active, ...(active.positive && { reason: 'Review positive tab order in context' }) },
      ]);
      if (active.tag === 'IFRAME' || active.id === null) {
        // The top document cannot identify individual stops inside a frame or shadow root.
        break;
      }

      const element = page.locator(`[data-assess-focus="${active.id}"]`);
      if (direction === 'forward') {
        await check('3.2.1', 'direct-focus-preserves-context', async () => {
          // Re-focusing after a blur also detects synchronous focus redirection.
          await element.evaluate(node => node.blur());
          const previousUrl = page.url();
          const previousWindows = windows();
          await element.focus();
          await page.waitForTimeout(40);
          const after = await focus(page);
          return [after.id === active.id && previousUrl === page.url() &&
            previousWindows === windows(), { element: active, after }];
        });
        await check('2.4.7', 'focus-pixel-difference', async () => [await pixels(page, element, focusSample), active]);
      }
    }
    // trap: focus did not move at all -> 2.1.2 fail. loop: focus cycled -> 2.4.3 fail, and
    // 2.1.1/2.1.2 undecided (null) because later content may still be reachable another way.
    const result = trap ? false : complete ? true : null;
    await check('2.1.2', 'tab-traversal-exit', async () => [result, { direction, stops: seen.size, trap, loop }]);
    await check('2.1.1', 'native-tab-traversal', async () => [trap ? false : complete ? true : null,
      { direction, stops: seen.size, trap, loop }]);
    if (loop) await check('2.4.3', 'tab-cycle-before-end', async () => [null,
      { direction, stops: seen.size, loop, reason: 'Native traversal may wrap without focusing the body' }]);
  }
}
