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
      note.textContent = 'This PDF is printed from report.html. Evidence named in it (screenshots, browser folders such as ' +
        '“chromium”, and data files) is in that report’s folder under checks/evidence; open report.html there to follow those links. ' +
        'Links to Jira and the WCAG text work from the PDF.';
      const banner = document.querySelector('.coverage-banner');
      (banner || document.querySelector('main') || document.body).after(note);
    }
    const site = document.querySelector('.page-header__site')?.textContent.trim() || '';
    const run = document.querySelector('.page-header__meta')?.textContent.trim() || '';
    return [site, 'WCAG 2.1 Level AA', run].filter(Boolean).join(' · ');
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
