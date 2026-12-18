// Print report.html to report.pdf: Letter, tagged, with bookmarks and page numbers.
// Links to files in the run folder cannot work once the PDF leaves this machine, so they
// become plain text and a note says where the files are. Web links stay clickable.
// Usage: node pdf.mjs <report.html> <report.pdf>
import { chromium } from 'playwright';
import { resolve } from 'node:path';

const [, , html, pdf] = process.argv;
if (!html || !pdf) { console.error('usage: node pdf.mjs <report.html> <report.pdf>'); process.exit(2); }
const browser = await chromium.launch();
try {
  const page = await browser.newPage();
  await page.route('**/*', r => (r.request().url().startsWith('file://') ? r.continue() : r.abort()));
  await page.goto('file://' + resolve(html), { waitUntil: 'load' });
  await page.emulateMedia({ media: 'print' });
  const footer = await page.evaluate(() => {
    // Screen-reader-only text is clipped, and clipped text never reaches the PDF or its tags.
    // Print it 1px wide and almost transparent instead, so the tags and text extraction keep it.
    const style = document.createElement('style');
    style.textContent = `.sr, .pdf-sr { position: absolute !important; width: auto !important; height: auto !important;
      clip-path: none !important; overflow: visible !important; font-size: 1px !important; line-height: 1px !important;
      color: rgba(255, 255, 255, 0.01) !important; white-space: nowrap; }
      .progress { display: block !important; position: static !important; }
      .progress__bar { display: none !important; }`;
    document.head.append(style);
    // Grid links name a criterion and its status only in aria-label; Chromium tags the visible text.
    for (const a of document.querySelectorAll('a[aria-label]')) {
      const s = document.createElement('span');
      s.className = 'pdf-sr';
      s.textContent = ' ' + a.getAttribute('aria-label');
      a.append(s);
    }
    // Chromium tags <strong>, <b> and <em> as unmapped structure types that some readers skip.
    for (const el of [...document.querySelectorAll('strong, b, em')]) {
      const cs = getComputedStyle(el);
      const span = document.createElement('span');
      span.style.fontWeight = cs.fontWeight;
      span.style.fontStyle = cs.fontStyle;
      span.append(...el.childNodes);
      el.replaceWith(span);
    }
    // Outline titles come from heading text; give inline parts of a heading a separating space.
    for (const n of document.querySelectorAll('.board__n')) n.before(document.createTextNode(' '));
    let local = 0;
    for (const a of [...document.querySelectorAll('a[href]')]) {
      const href = a.getAttribute('href');
      if (/^(https?:|mailto:|#)/i.test(href)) continue;
      const span = document.createElement('span');
      span.className = 'pdf-local';
      span.append(...a.childNodes);
      a.replaceWith(span);
      local++;
    }
    if (local) {
      const note = document.createElement('p');
      note.className = 'coverage-banner coverage-banner--info pdf-note';
      note.textContent = 'This PDF is printed from report.html and is delivered with that report\u2019s folder. Evidence it names ' +
        'is in the folder: screenshots and per-browser results under checks/evidence (the \u201cchromium\u201d, \u201cfirefox\u201d and ' +
        '\u201cwebkit\u201d entries), check results in checks/checks.json, the page inventory in inventory.json, reproductions in ' +
        'judgment/repro, and the reviewer worksheet in manual-worksheet.md. Open report.html in the folder to follow those links; ' +
        'links to Jira and to the WCAG text work from this PDF.';
      const banner = document.querySelector('.coverage-banner');
      (banner || document.querySelector('main') || document.body).after(note);
    }
    const site = document.querySelector('.page-header__site')?.textContent.trim() || '';
    const run = document.querySelector('.page-header__meta')?.textContent.trim() || '';
    return [site, 'WCAG 2.1 Level AA', run].filter(Boolean).join(' \u00b7 ');
  });
  const esc = s => s.replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
  await page.pdf({
    path: pdf, format: 'Letter', printBackground: true, tagged: true, outline: true,
    displayHeaderFooter: true, headerTemplate: '<span></span>',
    footerTemplate: `<div style="font: 8px -apple-system, Helvetica, Arial, sans-serif; color: #4a5568; width: 100%; padding: 0 0.5in; display: flex; justify-content: space-between;"><span>${esc(footer)}</span><span>Page <span class="pageNumber"></span> of <span class="totalPages"></span></span></div>`,
    margin: { top: '0.5in', bottom: '0.65in', left: '0.5in', right: '0.5in' },
  });
} finally {
  await browser.close();
}
