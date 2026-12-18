export const criteria = ['2.1.1', '2.1.2', '2.4.3', '1.4.13', '2.1.4', '3.2.2'];
// The check names this family reports; the reproduction step finds a check's family by them.
export const checks = ['keyboard-widget-activation', 'keyboard-button-space', 'escape-closes-popup', 'escape-restores-trigger-focus',
  'hover-popup-behavior', 'focus-popup-behavior', 'printable-key-context', 'input-change-preserves-context'];

const triggers = '[aria-expanded], [aria-haspopup], [aria-controls], summary, [popovertarget], [aria-describedby], [data-bs-toggle=tooltip], [data-bs-toggle=popover]';
const popups = 'dialog:visible, [role=dialog]:visible, [role=alertdialog]:visible, [role=menu]:visible, [role=tooltip]:visible, [popover]:visible';
const visible = locator => locator.filter({ visible: true });
const settle = page => page.waitForTimeout(100);
// Classes a widget carries while it animates (Bootstrap's collapse, toast and offcanvas).
export const transitional = '.collapsing, .showing, .hiding';

// Widgets that animate (a Bootstrap panel while it is `collapsing`) ignore input and report a
// half-finished state until the transition ends. Wait, within a bound, until no transition class
// remains and every finite animation has finished; endless ones (spinners, marquees) are ignored.
// Returns false if the page never settles, so the caller records inconclusive, not fail.
async function settleWidgets(page, timeout = 2500) {
  await settle(page);
  return page.waitForFunction(busyClasses => !document.querySelector(busyClasses) &&
    document.getAnimations().every(animation => animation.playState !== 'running' ||
      !Number.isFinite(animation.effect?.getComputedTiming().endTime)),
  transitional, { timeout, polling: 50 }).then(() => true, error => {
    if (error.name === 'TimeoutError') return false;
    throw error;
  });
}
const unsettled = { reason: 'The widget was still animating after 2.5 s, so its state could not be read' };

async function popupTargets(page, trigger) {
  const selector = await trigger.evaluate(node => {
    const references = [node.getAttribute('aria-controls'), node.getAttribute('popovertarget'), node.getAttribute('aria-describedby')];
    return references.filter(Boolean).flatMap(value => value.trim().split(/\s+/))
      .filter(Boolean).map(id => '#' + CSS.escape(id)).join(', ');
  });
  return page.locator(selector || popups);
}

async function triggerState(trigger) {
  return trigger.evaluate(element => ({
    expanded: element.getAttribute('aria-expanded'),
    open: element.closest('details')?.open,
    pressed: element.getAttribute('aria-pressed'),
    selected: element.getAttribute('aria-selected'),
  }));
}

async function menus({ page, check, reset, selfTest, popupSample }) {
  const indexes = await page.locator(triggers).evaluateAll(nodes => nodes.flatMap((node, index) =>
    node.checkVisibility({ visibilityProperty: true, opacityProperty: true }) ? [index] : []));
  for (const index of indexes) {
    await reset();
    await page.mouse.move(0, 0);
    const trigger = page.locator(triggers).nth(index);
    const element = await trigger.evaluate(node => node.id || node.textContent.trim().slice(0, 70));
    const targets = await popupTargets(page, trigger);
    const visibleBefore = await visible(targets).count();
    const hasActivation = await trigger.evaluate(node =>
      node.matches('summary,[aria-expanded],[aria-haspopup],[aria-controls],[popovertarget]'));
    const isButton = hasActivation && await trigger.evaluate(node => node.matches('button, [role~="button"], input[type=button], input[type=submit]'));
    const activate = async key => {
      // A transition started by page load would swallow the key press.
      if (!await settleWidgets(page)) return { focused: false, settled: false, changed: false };
      await trigger.focus();
      // Some widgets open on focus; a key pressed during that animation is ignored too.
      if (!await settleWidgets(page)) return { focused: true, settled: false, changed: false };
      const before = await triggerState(trigger);
      const count = await visible(targets).count();
      if (!await trigger.evaluate(node => node === document.activeElement)) {
        return { before, focused: false, changed: false };
      }
      await page.keyboard.press(key);
      const settled = await settleWidgets(page);
      const after = await triggerState(trigger);
      const visibleAfter = await visible(targets).count();
      return { before, after, visibleBefore: count, visibleAfter, focused: true, settled,
        changed: settled && (JSON.stringify(before) !== JSON.stringify(after) || count !== visibleAfter) };
    };
    if (isButton) {
      // A lead, never a failure. Enter operating the control satisfies 2.1.1; a button role that
      // ignores Space is at most a role-expectation note under 4.1.2.
      await check('4.1.2', 'keyboard-button-space', async () => {
        const space = await activate('Space');
        if (space.changed) return [true, { element, space }];
        await reset();
        const enter = await activate('Enter');
        return [null, { element, space, enter, spaceOnly: Boolean(space.focused && enter.changed),
          reason: space.focused && enter.changed
            ? 'Enter operates this button but Space does not; review whether its role promises Space'
            : 'Neither Space nor Enter changed this button' }];
      });
      await reset();
    }
    const activation = hasActivation && await check('2.1.1', 'keyboard-widget-activation', async () => {
      const enter = await activate('Enter');
      if (enter.changed) return [true, { element, enter }];
      if (enter.settled === false) return [null, { element, enter, ...unsettled }];
      // A click is a control experiment: some aria-controls merely labels a relationship.
      await reset();
      if (!await trigger.evaluate(node => node.matches('summary,[aria-expanded],[aria-haspopup],[popovertarget]'))) {
        return [null, { element, enter, reason: 'No activation behavior identified' }];
      }
      if (!await settleWidgets(page)) return [null, { element, enter, ...unsettled }];
      const before = await triggerState(trigger);
      const count = await visible(targets).count();
      const url = page.url();
      await trigger.click();
      if (!await settleWidgets(page)) return [null, { element, enter, ...unsettled }];
      const clicked = page.url() === url &&
        (JSON.stringify(before) !== JSON.stringify(await triggerState(trigger)) || count !== await visible(targets).count());
      if (!clicked) return [null, { element, enter, clicked }];
      // A click works and Enter did not: retest Enter once on a fresh load before failing, so a
      // page whose scripts were still starting is not reported.
      await reset();
      const retest = await activate('Enter');
      if (retest.changed) return [true, { element, enter, retest }];
      return [retest.settled === false ? null : false, { element, enter, clicked, retest,
        ...(retest.settled === false ? unsettled : {}) }];
    });
    if (activation && await visible(targets).count() > visibleBefore) {
      const opened = visible(targets).first();
      const isMenuOrDialog = await opened.evaluate(node =>
        node.matches('dialog,[role=dialog],[role=alertdialog],[role=menu],[popover]'));
      if (isMenuOrDialog) {
        const close = await check('2.1.2', 'escape-closes-popup', async () => {
          await page.keyboard.press('Escape');
          await settle(page);
          const remaining = await visible(targets).count();
          return [remaining <= visibleBefore ? true : null, { element, remaining, reason: 'Escape alone cannot establish a keyboard trap' }];
        });
        await check('2.4.3', 'escape-restores-trigger-focus', async () => [
          close === null ? null : await trigger.evaluate(node => node === document.activeElement) ? true : null, { element },
        ]);
      }
    }

    const hover = page.locator(triggers).nth(index);
    const hoverTargets = await popupTargets(page, hover);
    for (const technique of ['hover', 'focus']) {
      await reset();
      await page.mouse.move(0, 0);
      await check('1.4.13', technique + '-popup-behavior', async () => {
        const reveal = () => technique === 'hover' ? hover.hover() : hover.focus();
        const initial = await visible(hoverTargets).count();
        await reveal();
        await settle(page);
        if (await visible(hoverTargets).count() <= initial) return [null, { element, reason: 'No additional popup observed; browser-native title tooltips are outside DOM observation' }];
        const popup = visible(hoverTargets).last();
        const popupText = (await popup.innerText()).trim().slice(0, 500);
        const crop = popupSample ? await popupSample(popup, technique, index) : null;
        // Keep the pointer in place while testing persistence.
        await page.waitForTimeout(650);
        const persistent = await visible(hoverTargets).count() > initial;
        let hoverable = false;
        if (persistent) {
          const box = await visible(hoverTargets).last().boundingBox();
          if (!box) throw new Error('Visible popup has no bounds');
          await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
          await settle(page);
          hoverable = await visible(hoverTargets).count() > initial;
        }
        // If pointer transfer dismissed the popup, reopen it before testing Escape.
        if (!hoverable) {
          await reveal();
          await settle(page);
        }
        const open = await visible(hoverTargets).count() > initial;
        await page.keyboard.press('Escape');
        await settle(page);
        const dismissed = open && await visible(hoverTargets).count() <= initial;
        // Escape left open a popup that covers other content: a clear failure. One that covers
        // nothing is exempt from dismissal, and other gaps (a timeout, a gap the pointer crossed)
        // need a person.
        const covers = open && !dismissed && await visible(hoverTargets).last().evaluate((node, owner) => {
          const box = node.getBoundingClientRect();
          return [...document.querySelectorAll('body *')].some(other => {
            if (node.contains(other) || other.contains(node) || other.id === owner) return false;
            if (![...other.childNodes].some(child => child.nodeType === Node.TEXT_NODE && child.textContent.trim()) &&
              !other.matches('a, button, input, select, textarea, img')) return false;
            const rect = other.getBoundingClientRect();
            return rect.width > 1 && rect.height > 1 && getComputedStyle(other).visibility === 'visible' &&
              Math.min(box.right, rect.right) - Math.max(box.left, rect.left) > 4 &&
              Math.min(box.bottom, rect.bottom) - Math.max(box.top, rect.top) > 4;
          });
        }, element);
        return [persistent && hoverable && dismissed ? true : selfTest || covers ? false : null,
          { element, technique, popupText, crop, persistent, hoverable, dismissed, covers,
            reason: covers ? 'Escape did not close a popup that covers other content'
              : 'Review obstruction, exemptions and other dismissal mechanisms' }];
      });
    }
  }
}

async function shortcuts(page, check, reset) {
  await check('2.1.4', 'printable-key-context', async () => {
    const snapshot = () => page.evaluate(() => ({
      url: location.href,
      text: document.body.innerText,
      widgets: [...document.querySelectorAll('input, select, [aria-expanded], [aria-pressed], [aria-selected], details, dialog')]
        .map(node => [node.value, node.checked, node.open, ...['expanded', 'pressed', 'selected']
          .map(state => node.getAttribute('aria-' + state))]),
    }));
    const findings = [];
    // Fields that change with no key pressed (clocks, tickers, live data) cannot show a
    // shortcut; they are excluded and reported, and the check is inconclusive if they hide everything.
    const noisy = new Set();
    const differ = (a, b) => Object.keys(a).filter(field => JSON.stringify(a[field]) !== JSON.stringify(b[field]));
    // Space (32) is skipped: it scrolls the page by default, which is not a content shortcut.
    for (let code = 33; code <= 126; code++) {
      await page.evaluate(() => {
        document.body.tabIndex = -1;
        document.body.focus();
      });
      const key = String.fromCharCode(code);
      const before = await snapshot();
      await page.waitForTimeout(20);
      const control = await snapshot();
      differ(before, control).forEach(field => noisy.add(field));
      await page.keyboard.press(key === ' ' ? 'Space' : key);
      await page.waitForTimeout(20);
      const after = await snapshot();
      const changes = differ(control, after).filter(field => !noisy.has(field));
      if (changes.length) {
        await reset();
        await page.evaluate(() => { document.body.tabIndex = -1; document.body.focus(); });
        const repeatBefore = await snapshot();
        await page.waitForTimeout(20);
        const repeatControl = await snapshot();
        await page.keyboard.press(key);
        await page.waitForTimeout(20);
        const repeatAfter = await snapshot();
        const repeated = changes.filter(field =>
          JSON.stringify(repeatBefore[field]) === JSON.stringify(repeatControl[field]) &&
          JSON.stringify(control[field]) === JSON.stringify(repeatControl[field]) &&
          JSON.stringify(after[field]) === JSON.stringify(repeatAfter[field]));
        if (repeated.length) findings.push({ key, changes: repeated });
        else changes.forEach(field => noisy.add(field));
        await reset();
      }
    }
    const evidence = { tested: 'ASCII 33–126', findings: findings.slice(0, 8), ignoredBackgroundChanges: [...noisy] };
    if (findings.length) return [false, evidence];
    return [noisy.size ? null : true, evidence];
  });
}

async function inputs({ page, check, reset }) {
  const selector = 'select:enabled:visible, input:is([type=radio],[type=checkbox]):enabled:visible';
  const count = await page.locator(selector).count();
  for (let index = 0; index < count; index++) {
    await reset();
    const input = page.locator(selector).nth(index);
    await check('3.2.2', 'input-change-preserves-context', async () => {
      const before = await input.evaluate(node => ({
        element: node.id || node.name || node.type,
        select: node.matches('select'),
        checked: node.checked,
        option: node.matches('select') ? [...node.options].findIndex(option =>
          !option.selected && !option.disabled && !option.closest('optgroup[disabled]')) : -1,
        radio: node.type === 'radio',
      }));
      if (before.select ? before.option < 0 : before.radio && before.checked) {
        return [null, { ...before, reason: 'No alternate value for this control' }];
      }
      await input.focus();
      const url = page.url();
      const windows = page.context().pages().length;
      // A filter that records its value in the address with the History API keeps the same
      // document and focus; only a replaced document or a new window is a change of context.
      await input.evaluate(node => { window.__assessSameDocument = true; window.__assessInput = node; });
      if (before.select) await input.selectOption({ index: before.option });
      else await page.keyboard.press('Space');
      await settle(page);
      await page.waitForLoadState('domcontentloaded');
      // An AJAX filter (Drupal Views) replaces the form and puts focus on the new copy of the
      // control; wait for it, and count focus on a replacement with the same name as kept.
      await page.waitForLoadState('networkidle', { timeout: 2500 }).catch(() => {});
      await settleWidgets(page);
      const kept = await page.evaluate(() => {
        if (window.__assessSameDocument !== true) return null;
        const old = window.__assessInput, active = document.activeElement;
        return { focused: active === old || (!old.isConnected && Boolean(old.name) &&
          active?.tagName === old.tagName && active.name === old.name), replaced: !old.isConnected };
      }).catch(() => null);
      const navigated = !kept || page.context().pages().length !== windows;
      const focused = !navigated && kept.focused;
      const changed = navigated || kept.replaced || await input.evaluate((node, previous) =>
        previous.select ? node.options[previous.option]?.selected : node.checked !== previous.checked, before);
      return [navigated || !focused ? false : changed ? true : null,
        { element: before.element, navigated, focused, changed, replaced: Boolean(kept?.replaced),
          addressChanged: page.url() !== url }];
    });
  }
}

export async function run(context) {
  await menus(context);
  await context.reset();
  await shortcuts(context.page, context.check, context.reset);
  await context.reset();
  await inputs(context);
}
