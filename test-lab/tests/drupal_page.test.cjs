const {test} = require('node:test');
const assert = require('node:assert/strict');
const {checkRenderedDiagnostics} = require('../scripts/drupal_page.cjs');

test('visible diagnostics fail without copying the page into the error', () => {
  for (const prefix of ['Deprecated', 'PHP Warning', 'Notice', 'Fatal error', 'Parse error']) {
    assert.throws(() => checkRenderedDiagnostics(prefix + ':\nprivate detail\nin /some/path.php on line 46'),
      e => e.message.startsWith('Visible PHP diagnostic') && !e.message.includes('private'));
  }
  assert.throws(() => checkRenderedDiagnostics('The website encountered an unexpected error. Try again later.'), /Drupal/);
  assert.throws(() => checkRenderedDiagnostics('  '), /Missing/);
});
test('ordinary editorial notices pass', () => {
  checkRenderedDiagnostics('Notice: site maintenance this weekend.\nDeprecated: older releases.');
});
