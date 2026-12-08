export const criteria = ['3.3.1', '3.3.3'];
// The check names this family reports; the reproduction step finds a check's family by them.
export const checks = ['form-error-text', 'form-error-suggestion'];
// 3.3.3 is only ever a lead or a pass: whether a suggestion is known is for a person.
export const leadOnly = ['3.3.3'];

// Account, login and administration paths are never submitted, and nor are searches.
export const SKIP_PATH = /^\/(?:user|admin|login|logout|saml|simplesaml)(?:\/|$)|\/(?:user|admin)\/|log-?in/i;
const MAX_FORMS = 3;

// Forms on this page-state that may be submitted: visible, posting to the local origin, not a search
// and not an account path, with a required field or an email field to get wrong.
const candidates = page => page.evaluate(skip => {
  const skipPath = new RegExp(skip, 'i');
  const visible = node => node.checkVisibility({ visibilityProperty: true, opacityProperty: true }) && node.getClientRects().length > 0;
  return [...document.forms].map((form, index) => {
    const action = new URL(form.getAttribute('action') || location.href, location.href);
    const fields = [...form.elements].filter(node => !node.disabled && node.matches(
      'input:not([type=hidden],[type=submit],[type=button],[type=reset],[type=image]),select,textarea'));
    const required = fields.filter(node => node.required || node.getAttribute('aria-required') === 'true' ||
      node.closest('.form-item,.form-group,.field,.js-form-item')?.querySelector('label.form-required,label.required,.form-required'));
    const email = fields.find(node => node.type === 'email' || /e-?mail/i.test(`${node.name} ${node.id} ${node.autocomplete}`));
    const search = form.matches('[role=search],[class*=search i],[id*=search i]') ||
      Boolean(form.querySelector('[role=search],input[type=search]')) || /search/i.test(action.pathname) ||
      fields.some(node => /^(q|s|keys|search|query|search_api_fulltext|fulltext)$/i.test(node.name));
    const label = form.getAttribute('aria-label') || document.getElementById(form.getAttribute('aria-labelledby') || '')?.textContent.trim() ||
      form.id || form.getAttribute('name') || [...form.classList].slice(0, 2).join(' ') || `form ${index + 1}`;
    const reason = !visible(form) ? 'hidden' : action.origin !== location.origin ? 'action is off the local origin'
      : skipPath.test(action.pathname) || skipPath.test(location.pathname) ? 'account or administration path'
        : search ? 'search form' : !required.length && !email ? 'no required or email field' : null;
    return { index, id: form.id, label: label.slice(0, 80), action: action.pathname + action.search,
      method: (form.getAttribute('method') || 'get').toLowerCase(), required: required.length, email: Boolean(email), reason };
  });
}, SKIP_PATH.source);

const ERRORISH = '\\b(required|invalid|error|errors|must|please|enter|valid|missing|incorrect|format|wrong|cannot|empty|blank)\\b';
// An error that says how to fix the input, not only that it is wrong.
const SUGGESTION = /@|\bformat\b|\bexample\b|e\.g\.|\bsuch as\b|\blike\b|\bvalid (?:e-?mail|email address|address)\b|\binclude\b|\bshould\b|\bmust (?:contain|include|be|have)\b/i;

export async function run({ page, check, reset, save, allowSubmit }) {
  const forms = (await candidates(page)).filter(form => !form.reason).slice(0, MAX_FORMS);
  for (const form of forms) {
    await reset();
    const locator = page.locator('form').nth(form.index);
    const marker = `assess-${Date.now()}-${form.index}`;
    // Empty every required field and put an obviously invalid address in an email field.
    const before = await locator.evaluate((node, marker) => {
      window.__assessFormMark = marker;
      window.__assessInvalid = [];
      node.addEventListener('invalid', event => window.__assessInvalid.push({
        key: event.target.id || event.target.name, message: event.target.validationMessage }), true);
      const signature = element => {
        const style = getComputedStyle(element);
        return [style.borderColor, style.backgroundColor, style.outlineColor, style.outlineStyle, style.boxShadow, style.color, element.className].join('|');
      };
      const fields = [...node.elements].filter(element => !element.disabled && element.matches(
        'input:not([type=hidden],[type=submit],[type=button],[type=reset],[type=image]),select,textarea'));
      const keys = [];
      let email = null;
      for (const element of fields) {
        const key = { id: element.id, name: element.name, type: element.type };
        const isEmail = !email && (element.type === 'email' || /e-?mail/i.test(`${element.name} ${element.id} ${element.autocomplete}`));
        if (element.matches('input[type=checkbox],input[type=radio]')) element.checked = false;
        else if (element.matches('select')) { if ([...element.options].some(option => option.value === '')) element.value = ''; }
        else { try { element.value = isEmail ? 'not-an-email' : ''; } catch {} }
        element.dispatchEvent(new Event('input', { bubbles: true }));
        element.dispatchEvent(new Event('change', { bubbles: true }));
        if (isEmail) email = key;
        const required = element.required || element.getAttribute('aria-required') === 'true' ||
          Boolean(element.closest('.form-item,.form-group,.field,.js-form-item')?.querySelector('label.form-required,label.required,.form-required'));
        if (required || isEmail) keys.push({ ...key, email: isEmail, signature: signature(element) });
      }
      const submitter = node.querySelector('button[type=submit],input[type=submit],button:not([type])');
      return { lines: document.body.innerText.split('\n').map(line => line.trim()).filter(Boolean), keys, email,
        path: location.pathname, submitterDisabled: Boolean(submitter?.disabled), hasSubmitter: Boolean(submitter) };
    }, marker);
    const identity = { form: { id: form.id, label: form.label, action: form.action, method: form.method },
      element: { tag: 'form', text: form.label }, text: form.label };
    if (before.submitterDisabled) {
      await check('3.3.1', 'form-error-text', async () => [null, { ...identity,
        reason: 'The submit button is disabled until the form is filled in; check how errors are shown when it is enabled' }]);
      continue;
    }
    const navigations = [];
    const onRequest = request => {
      if (request.isNavigationRequest() && request.frame() === page.mainFrame()) navigations.push(request.url());
    };
    page.on('request', onRequest);
    allowSubmit(true);
    try {
      await page.evaluate(() => { window.__assessAllowSubmit = true; });
      const submitter = locator.locator('button[type=submit],input[type=submit],button:not([type])').first();
      const clicked = before.hasSubmitter && await submitter.click({ timeout: 1500 }).then(() => true, () => false);
      if (!clicked) await locator.evaluate(node => HTMLFormElement.prototype.requestSubmit.call(node)).catch(() => {});
      await page.waitForTimeout(700);
      if (navigations.length) await page.waitForLoadState('domcontentloaded', { timeout: 10000 }).catch(() => {});
      await page.waitForLoadState('networkidle', { timeout: 2500 }).catch(() => {});
      await page.waitForTimeout(300);
    } finally {
      allowSubmit(false);
      page.off('request', onRequest);
    }
    const after = await page.evaluate(({ before, marker, errorish }) => {
      const pattern = new RegExp(errorish, 'i');
      const visible = node => node.checkVisibility({ visibilityProperty: true, opacityProperty: true }) && node.getClientRects().length > 0;
      const newDocument = window.__assessFormMark !== marker;
      const old = new Set(before.lines);
      const added = document.body.innerText.split('\n').map(line => line.trim()).filter(line => line && line.length <= 300 && !old.has(line));
      const containers = [...document.querySelectorAll('[role=alert],.messages--error,.messages.error,.alert-danger,.form-item--error-message,' +
        '.invalid-feedback,.error-message,.field-error,[class*=error-message],[class*=errormessage],[class*=error-text]')].filter(visible);
      const fromContainers = containers.map(node => node.innerText.trim()).filter(text => text && !old.has(text));
      const errors = [...new Set([...added.filter(line => pattern.test(line)), ...fromContainers])].slice(0, 8);
      const native = newDocument ? [] : window.__assessInvalid || [];
      const live = containers.some(node => node.matches('[role=alert],[aria-live]') || node.closest('[aria-live],[role=alert],[role=status]')) ||
        (window.__assessEvidence?.liveChanges || []).some(change => errors.some(error => change.text.includes(error)));
      const signature = element => {
        const style = getComputedStyle(element);
        return [style.borderColor, style.backgroundColor, style.outlineColor, style.outlineStyle, style.boxShadow, style.color, element.className].join('|');
      };
      const text = node => node?.innerText?.trim() || node?.textContent?.trim() || '';
      const fields = before.keys.map(key => {
        const element = (key.id && document.getElementById(key.id)) || (key.name && document.getElementsByName(key.name)[0]) || null;
        if (!element) return { ...key, signature: undefined, missing: true };
        const described = (element.getAttribute('aria-describedby') || '').split(/\s+/).filter(Boolean)
          .map(id => text(document.getElementById(id))).filter(Boolean);
        const label = [...(element.labels || [])].map(text).join(' ');
        const nativeMessage = native.find(event => event.key === (key.id || key.name))?.message || '';
        const item = element.closest('.form-item,.form-group,.field,.js-form-item,fieldset') || element.parentElement;
        const adjacent = text(item).split('\n').map(line => line.trim()).filter(line => line && !old.has(line) && pattern.test(line));
        const describedError = described.filter(line => pattern.test(line) || !old.has(line));
        const labelError = errors.some(error => label.includes(error) && !old.has(label));
        const programmatic = element.getAttribute('aria-invalid') === 'true' || describedError.length > 0 || labelError || Boolean(nativeMessage);
        return { id: key.id, name: key.name, email: key.email, ariaInvalid: element.getAttribute('aria-invalid'),
          describedBy: described.slice(0, 3), adjacent: adjacent.slice(0, 3), nativeMessage, programmatic,
          styleChanged: signature(element) !== key.signature };
      });
      const active = document.activeElement;
      const focusOnError = Boolean(active && active !== document.body && (fields.some(field =>
        (field.id && active.id === field.id) || (field.name && active.name === field.name)) ||
        containers.some(node => node.contains(active)) || errors.some(error => text(active).includes(error))));
      return { newDocument, path: location.pathname, added: added.slice(0, 8), errors, native, live, fields, focusOnError,
        focus: active ? `${active.localName}${active.id ? '#' + active.id : ''}` : null };
    }, { before, marker, errorish: ERRORISH }).catch(error => ({ failed: String(error.message).split('\n')[0] }));
    if (after.failed) {
      await check('3.3.1', 'form-error-text', async () => [null, { ...identity, reason: `Could not read the page after submitting: ${after.failed}` }]);
      continue;
    }
    const textError = after.errors.length > 0 || after.native.length > 0;
    const flagged = after.fields.filter(field => field.programmatic || field.adjacent.length || field.styleChanged);
    const loose = flagged.filter(field => !field.programmatic);
    const evidence = { ...identity, newDocument: after.newDocument, textErrors: after.errors, native: after.native,
      fields: after.fields, focus: after.focus, focusOnError: after.focusOnError, live: after.live,
      colourOnly: !textError && after.fields.some(field => field.styleChanged) };
    let verdict;
    if (!textError && after.newDocument) {
      verdict = [null, { ...evidence, added: after.added,
        reason: 'The form loaded a page with no error text after an invalid submission; check whether it accepted it' }];
    } else if (!textError) {
      verdict = [false, { ...evidence, reason: evidence.colourOnly
        ? 'An invalid submission marked fields only by colour, with no error text'
        : 'An invalid submission showed no error at all' }];
    } else if (!flagged.some(field => field.programmatic) || loose.length) {
      verdict = [null, { ...evidence, reason: `Error text appears but is not tied to ${loose.length
        ? loose.map(field => field.name || field.id).join(', ') : 'any field'} by aria-describedby, aria-invalid or its label` }];
    } else {
      verdict = [true, { ...evidence, reason: after.native.length && !after.errors.length
        ? 'The browser named each invalid field (native validation message)' : 'Error text appears and is tied to its field' }];
    }
    if (verdict[0] !== true) {
      const shot = await page.locator('form').nth(form.index).screenshot({ timeout: 1500, animations: 'disabled' })
        .catch(() => page.screenshot({ timeout: 3000 }).catch(() => null));
      if (shot) verdict[1].screenshot = await save(`form-${form.index}-after.png`, shot);
    }
    await check('3.3.1', 'form-error-text', async () => verdict);

    const email = after.fields.find(field => field.email);
    const emailText = email ? [...email.describedBy.filter(line => new RegExp(ERRORISH, 'i').test(line)), ...email.adjacent,
      email.nativeMessage, ...after.errors.filter(error => /e-?mail/i.test(error))].filter(Boolean) : [];
    if (emailText.length) {
      const suggested = emailText.some(line => SUGGESTION.test(line));
      await check('3.3.3', 'form-error-suggestion', async () => [suggested ? true : null, { ...identity, emailErrors: emailText.slice(0, 4),
        reason: suggested ? 'The error for an invalid email address says how to correct it'
          : 'The error for an invalid email address does not say how to correct it' }]);
    }
  }
}
