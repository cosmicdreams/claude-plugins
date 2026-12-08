import { liveStatus } from './evidence.mjs';

export function validateStates(states) {
  if (!Array.isArray(states)) throw new Error('States must be an array');
  const names = new Set();
  for (const state of states) {
    if (typeof state?.name !== 'string' || !state.name.trim() || names.has(state.name) ||
        !Array.isArray(state.steps) || !state.steps.length) throw new Error('Invalid or duplicate scripted state');
    names.add(state.name);
    for (const step of state.steps) {
      if (!step || Object.keys(step).length !== 1) throw new Error('Expected one action per state step');
      const [[action, input]] = Object.entries(step);
      const selector = input?.selector;
      if (action === 'click' && typeof input === 'string' && input.trim()) continue;
      if (action === 'wait' && ((typeof input === 'string' && input.trim()) || (Number.isInteger(input) && input >= 0 && input <= 5000))) continue;
      if (typeof selector === 'string' && selector.trim() &&
          (action === 'fill' && typeof input.value === 'string' || action === 'press' && typeof input.key === 'string')) continue;
      throw new Error('Invalid scripted ' + action + ' step');
    }
  }
  return states;
}

export async function replay(page, state, trace) {
  if (!state) return;
  for (const [index, step] of state.steps.entries()) {
    const [[action, input]] = Object.entries(step);
    // Tell the page's observer which step is running, so changes after it are tied to it.
    await page.evaluate(number => { if (window.__assessEvidence) window.__assessEvidence.step = number; }, index + 1).catch(() => {});
    if (action === 'wait') {
      if (typeof input === 'number') await page.waitForTimeout(input);
      else await page.locator(input).first().waitFor({ state: 'visible', timeout: 10000 });
    } else if (action === 'click') await page.locator(input).first().click();
    else if (action === 'fill') {
      const control = page.locator(input.selector).first();
      if (await control.evaluate(node => node instanceof HTMLSelectElement)) await control.selectOption(input.value);
      else await control.fill(input.value);
    } else await page.locator(input.selector).first().press(input.key);
    if (trace) trace.push({ step, status: await liveStatus(page) });
  }
}
