// Check rendered text separately from the server log window. Never echo page content.
function checkRenderedDiagnostics(text) {
  if (typeof text !== 'string' || !text.trim()) {
    throw new Error('Missing rendered page text');
  }
  const detail = /(?:^|\n)\s*(?:PHP\s+)?(Deprecated|Warning|Notice|Fatal error|Parse error|Recoverable fatal error)\s*:[\s\S]{0,2000}?\bon line\s+\d+\b/i.exec(text);
  if (detail) throw new Error('Visible PHP diagnostic (' + detail[1] + ')');
  if (/The website encountered an unexpected error\. Try again later\./i.test(text)) {
    throw new Error('Visible Drupal error page');
  }
}

module.exports = { checkRenderedDiagnostics };
