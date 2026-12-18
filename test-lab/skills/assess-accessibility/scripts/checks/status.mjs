// 4.1.3 leads from what a scripted state's interaction changed on the page. Neither is a failure or a
// pass: a person decides. Text that changed inside a live region (role status, alert or log, or
// aria-live) is announced by a screen reader, so it is a lead toward a pass; visible text that
// appeared after a step with no live region is a lead toward a failure.
export const criterion = '4.1.3';
const MAX_SILENT = 5;

const describe = entry => {
  const [[action, input]] = Object.entries(entry?.step ?? { none: '' });
  if (action === 'none') return 'the page loaded';
  if (typeof input === 'string') return `${action} ${input}`;
  return action === 'fill' ? `fill ${input.selector} with "${input.value}"` : `press ${input.key} in ${input.selector}`;
};

export function statusReadings(status, stateTrace = []) {
  const live = (status?.changes ?? []).filter(change => change.step > 0 && change.text).map(change => ({
    check: 'status-message-live',
    evidence: { kind: 'live-region-update', text: change.text, region: change.role || `aria-live=${change.live}`,
      step: change.step, after: describe(stateTrace[change.step - 1]) },
  }));
  const announced = new Set((status?.changes ?? []).map(change => change.text.toLowerCase()));
  // Results usually arrive as several blocks at once: one reading per step, naming the first and how many.
  const groups = new Map();
  for (const item of status?.silent ?? []) {
    if (!(item.step > 0 && item.visible) || announced.has(item.text.toLowerCase())) continue;
    if (!groups.has(item.step)) groups.set(item.step, []);
    groups.get(item.step).push(item);
  }
  const silent = [...groups].slice(0, MAX_SILENT).map(([step, items]) => ({
    check: 'status-message-silent',
    evidence: { kind: 'silent-update', text: items[0].text.slice(0, 120), blocks: items.length,
      element: items[0].id ? `${items[0].tag}#${items[0].id}` : items[0].tag,
      step, after: describe(stateTrace[step - 1]),
      reason: 'Text appeared after this step with no live region, so a screen reader would not announce it' },
  }));
  return [...live, ...silent];
}
