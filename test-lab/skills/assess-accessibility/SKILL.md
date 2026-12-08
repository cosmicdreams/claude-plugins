---
name: assess-accessibility
description: >
  Assess a locally running DDEV site against WCAG 2.1 Level AA: a Screaming Frog crawl runs
  axe on every page, Playwright checks keyboard, focus, zoom, reflow and contrast in three
  browsers and captures evidence, a judgment step proposes verdicts for what automation
  cannot decide, and the report groups defects by root cause and checks itself against known
  issues. Not for SEO crawling, and never for a remote URL.
---

# Assess accessibility (WCAG 2.1 AA)

Produces a verdict for all 50 WCAG 2.1 Level A and AA success criteria on a local DDEV site. Only confirmed evidence fails a criterion. A browser-check failure on its own proposes a fail, and a judgment step reviews the captured evidence for the rest and proposes verdicts; both stay "proposed" until a person confirms them. Nothing becomes compliant because automation found nothing.

## Rules

- **Local DDEV sites only.** The target comes from `ddev describe -j` in the running project root. Discovery checks the origin and validates redirect destinations. Screaming Frog uses an isolated profile and a proxy that connects only to the local DDEV origin. The render self-test verifies that JavaScript uses the proxy before starting the crawl.
- **Discovery runs by default.** It uses the home page, same-origin links, sitemap URLs rewritten to the DDEV origin, and published public pages and routes from Drupal when available. It skips administrative and account paths, keeps up to 48 query states per path, and keeps only `page=1` for pager parameters. It records discovered documents separately and submits only public HTML pages to Screaming Frog. Embedded documents and other rendered resources do not count as pages.
- **Incomplete evidence fails the run.** Required exports must exist, the crawl must finish, every HTML page must have an axe count, and every rendered page must reference at least one stylesheet Screaming Frog fetched successfully. Zero stylesheet fetches or missing inventory columns also fail the run. A render timeout counts as recovered only when Screaming Frog logs an automatic retry and the final exports prove axe and stylesheet coverage for that page.
- **Never mark a criterion compliant because automation found nothing.** See Scoring.

## Setup (once per machine)

1. Screaming Frog SEO Spider 25.1 or later, licensed, with the EULA accepted in the app once. JavaScript rendering and the command line need the licence.
2. Install the browser checks:

   ```zsh
   cd test-lab/skills/assess-accessibility/scripts/checks
   npm ci
   npx playwright install chromium firefox webkit
   ```

3. Python 3.11 or later and a running DDEV project. For Drupal, the inventory runs as an anonymous Drupal account via `ddev drush php:script -`. The script is sent on standard input.

The crawl config is `config/accessibility-local.json`. It enables JavaScript rendering at 1280 × 800, axe-core and rendered XPath extractions. Discovery supplies the list, and Screaming Frog skips its own sitemap discovery. Query strings stay enabled for page states and cache-busted stylesheets and scripts. The config excludes administrative paths, account paths and Drupal media embed endpoints.

## Run

One command, then one judgment step:

```zsh
scripts=test-lab/skills/assess-accessibility/scripts
python3 $scripts/jira_findings.py jira-map.json findings.json        # optional: known issues
python3 $scripts/run_assessment.py \
  --project ~/Sites/<PROJECT>/worktrees/<worktree> --site www.example.org \
  [--findings findings.json] [--states states.json] [--manual manual.json] [--jira-links jira-links.json] \
  [--compare-to <earlier run folder>] [--max-templates 25] [--jobs-per-browser 2] [--out <run folder>]
# decide judgment/*.md, write judgment/proposals.json (and precision.json), then:
python3 $scripts/judge.py apply <run folder>
# send <run folder>/expert-guide.html to the accessibility expert; with the answers they download:
python3 $scripts/guide_answers.py answers.json <run folder>
```

`--states` takes a pages manifest whose entries carry scripted `states` (click, fill, press, wait), such as an opened and an applied filter. The browser checks, pixel contrast and evidence capture run on each state as well as on the representatives.

The run folder defaults to `<project>/analysis-reports/accessibility-<date-time>/` and contains:

| File | What |
| --- | --- |
| `report.html` | The report: coverage line, verdict, 50-criterion board, root causes to fix by severity, proposals to confirm and criteria to check by hand, detail table, method with the known-issue validation |
| `report.pdf` | The same report printed to Letter: tagged, with bookmarks and page numbers. Links to files in the run folder become plain text with a note saying where the evidence is; Jira and WCAG links stay live. `judge.py apply` reprints it |
| `report.json` | Everything the report says, including `root_causes` and `validation`, for comparison and other tools |
| `report.json` `claims` | Each number and fact the report prints in its key places, with the query that checks it (see Claims below) |
| `proposed-jira-issues.md` | A draft of Jira issues, never filed, from the root causes with no open Jira match: A confirmed failures, B awaiting confirmation, C possible regressions of closed issues, D axe best-practice advice. Each row has a proposed `[Component] problem` summary (the component is a placeholder from the template or page name), WCAG criteria, severity, sample page, reach (from the claims), evidence paths and steps to reproduce. `assess.py` and `judge.py apply` rewrite it, and a person reproduces each row before filing it |
| `expert-guide.html` | The guide for the accessibility expert who reviews the run by hand (see Expert guide below). Self-contained, works offline from the run folder and prints |
| `manual-worksheet.md` | The same work as a Markdown checklist, kept for compatibility: proposed verdicts to confirm and criteria a person must decide, with steps and automated leads |
| `judgment/` | `<criterion>.md` review packets, `precision-sample.md`, `README.md`; the reviewer adds `proposals.json`, `precision.json` and `usage.json` |
| `run.json` | The reducer's inputs (frog exports, pages, checks, site, baseline, meta, run date, findings, manual, Jira links, crawl list) and a manifest of what produced the run: the tool's git commit, Screaming Frog, axe rules, Playwright and browser versions, the SHA-256 of the crawl config and crawl list, the DDEV project and the site commit. Paths inside the run folder are relative. `assess.py --run` and `judge.py apply` re-render from it |
| `assess-args.json` | The same reducer arguments as command-line flags, kept for runs that predate `run.json` |
| `frog/` | Screaming Frog exports and log; `frog-result.json` holds the wrapper result |
| `discovery/` | `crawl-list.txt`, `discovery.json` with page sources and exclusions, and `documents.json` with local non-HTML URLs |
| `documents.json`, `documents/` | Every discovered document's result, one per unique file (SHA-256) with every URL that served it, and the cached files, named `<sha256>.<type>` (see Documents) |
| `pages.json` | Sampled templates and reasons for choosing their representative pages |
| `inventory.json` | Per-page rendered counts for media, autoplay, motion tags, refresh, search, forms, input types, autocomplete, personal-data inputs, language attributes, access keys, PDF links and navigation landmarks |
| `issues.json` | Axe violations and incomplete leads grouped separately by rule and normalized target, with raw and distinct counts, criteria, affected pages and templates, and a third-party indicator |
| `run-meta.json` | Counts of fetched stylesheets and scripts, rendered pages with a fetched stylesheet, axe coverage and inventory coverage, and `timing`: wall seconds for discovery, crawl, verify, selftest, checks, documents, reduce, pdf and judge_prepare |
| `checks/evidence/<template>/<page-state>/<browser>/transcript.txt`, `transcript.json` | A text transcript of what the browser exposes to assistive technology, per sampled page-state and browser (see Transcripts). `aria-snapshot.txt` beside them is Playwright's ARIA snapshot of the page. `python3 $scripts/transcript_audio.py` adds `transcript.wav` for pages you name |
| `checks/`, `checks-selftest/` | Playwright results (`checks.json`), pixel contrast (`contrast.json`), screenshots and crops under `evidence/<template>/<page-state>/<browser>/` with `evidence.json`, and `run-meta.json` with coverage (with each check family's milliseconds per page-state and browser) and crashes; the self-test must fail every detector first |
| `comparison.md`, `comparison.json` | With `--compare-to` (or `compare.py`): root causes fixed, new, still open and changed, status changes, pages affected and coverage, before and after |

To re-render a run, never retype its flags: `python3 $scripts/assess.py --run <run folder>` reads `run.json` (or `assess-args.json`), adds `judgment/proposals.json` and `judgment/precision.json` when they exist, keeps the run's own date, and writes into the run folder. A flag you pass still overrides what the run recorded. Without `--run`, the date defaults to today and proposals are dropped unless you pass `--proposals`.

`--crawl-list <file>` bypasses discovery and accepts only URLs on the primary DDEV origin. Use `--search-sample <term>` to override the discovery keyword (`parking` by default), or `--no-drupal-inventory` for sitemap and link discovery alone. `--skip-crawl <frog export folder>` reuses exports that contain the required stylesheet and inventory evidence.

## What decides each criterion

- **Screaming Frog, every page:** axe-core violations of rules tagged with a WCAG 2.0/2.1 A or AA criterion. The rule-to-criterion map is `scripts/criteria.py`, because the export's Guidelines column names only a level, never criterion numbers. Best-practice rules and axe "incomplete" results become leads, never failures. WCAG 2.2-only and AAA rules are out of scope. The bulk violation and incomplete exports supply the evidence. Grouping removes target IDs and numeric variations. A grouped sample retains the original target or HTML snippet. Third-party detection uses widget markers and external frame sources when present.
- **Playwright, representative pages in Chromium, Firefox and WebKit:** Templates of 50 pages or fewer use one typical page. Larger templates add the remaining page with the highest rendered word count. Error paths, error titles and access-denied headings are ineligible.
  - keyboard: Tab traversal, traps versus focus loops, skip link, focus visibility by pixel difference. A first stop counts as a skip link when its text says skip, jump, bypass or main content, or its target is or holds the main landmark; it passes when Enter puts focus on its target or the next Tab lands inside or after it, and fails when its target is missing or neither happens. Any other in-page link at the first stop, or none, is a lead that says whether landmarks are present: a missing skip link is not a failure on its own. Before the focus crop the pointer moves to a corner away from the element, and the crop waits, within 2.5 s, until no transition class or finite animation runs on the element or its ancestors and their boxes, opacity and transforms hold still, so a hover style left by a scripted click or a card panel still growing by script is not read as a missing indicator; unchanged crops of an element that never settles are inconclusive. WebKit traverses with Alt+Tab, which includes links; a complete WebKit traversal that reached no link on a page with visible links cannot pass. A trap needs both Tab and Shift+Tab to fail to leave the element when retried, so a headless browser stopping once at the top of the document is not a trap. Focus that moves during the fast traversal counts as a change of context only when focusing that element alone moves focus again after the page has settled, and the destination is visible; a move to a hidden or off-screen field is a lead. A move the later stop cannot reproduce is traced on freshly loaded pages, halving the recent stops until one moves focus to the same destination when focused alone; that element gets the finding, as a fail when the destination is visible;
  - layout: 200% text, 320 px reflow, WCAG text spacing. 200% text fails when text that was whole is cut off by an overflow-hidden box; new overlaps or replaced strings alone are leads. Reflow fails when the page scrolls sideways at 320 px and text in an ordinary box runs past the viewport; overflow from images, diagrams, video, embeds and code is a lead, and tables, maps and scroll regions are exempt;
  - interaction: hover/focus content, orientation, single-key shortcuts, context changes on focus and input. Hover or focus content passes when it stays open, can be hovered and Escape closes it, and fails when Escape leaves it open over other content; content that covers nothing is exempt from dismissal, so that and other gaps are leads. A widget's state is read only after its transitions settle (no `collapsing`-style class and no finite animation running, within 2.5 s), before and after focusing it and after the key press; a widget that never settles is inconclusive, not failing. A widget a click operates but Enter did not is retested once on a fresh load before it fails. Changing an input changes context only when the document is replaced or a window opens: a filter that writes its value to the address with the History API, keeping the document and focus, does not, and nor does an AJAX filter that replaces the form and puts focus on the new copy of the control (same name), read once the network is idle;
  - focus order map: each forward Tab stop is recorded in order (role and name, document box, DOM index, whether its focus crop changed) in `focus-order.json` in the evidence folder, with `page-focus-order.png`, a full-page screenshot numbering each stop at its box (red where no focus change was seen). A stop that is hidden, zero-size or wholly cut off by an ancestor that clips its overflow (a menu collapsed to no height), read again after 0.7 s so a panel growing open on focus is not counted, fails 2.4.3 (`tab-stop-order`); a stop outside the page or beside the viewport after focus scrolled it (an off-canvas menu moved aside, an expanding search field) is a lead. `clip` counts only on absolutely positioned boxes. Focus that reaches the page body while visible tabbable elements remain ahead of the last stop (`focus-lost-to-body`) fails 2.4.3 and leaves 2.1.1 and 2.1.2 undecided. A stop more than 100 px above the previous one in the same column and the same region (`focus-order-visual-jump`) is a lead only, never blocking the 2.4.3 proposed pass: moves between header, navigation, main and footer, into a dialog, and stops in fixed or sticky boxes are skipped;
  - motion and timing (Chromium only, since motion, flash and self-navigation readings do not depend on the browser engine and the six-second watch is the slowest check; `run-meta.json` records `motionEngine`, the other browsers write no motion rows, and the report's Method says so): with no input and at the desktop size, the viewport is captured as fast as the browser allows (at least 50 ms apart) until 6.5 s after the document started (at least 3 s), times counted from that start, each frame kept only as the mean luminance of 16 px blocks; full frames are written at half size only for a finding. A region of at least 12 blocks still changing after 5 s, in repeated bursts, for 2 s or more, or on a page running an interval timer or an endless animation, is auto-moving content (`auto-moving-content`): it fails 2.2.2 with no pause, stop or play control near it, and is a lead when one is there or only carousel controls are. More than six opposing luminance changes of at least 0.1 (the darker below 0.8) in one second, over more than 25% of any 341 × 256 px area, fails 2.3.1 (`flash-threshold`), labelled an approximation of the general flash threshold (red flashes are not measured); a clean reading at under 8 frames a second is inconclusive. A main-frame navigation or reload during the window fails 2.2.1 (`self-navigation`);
  - form errors: on each page-state, up to three visible forms with a required or email field are submitted once with required fields empty and `not-an-email` in the email field, by clicking their submit button. Forms posting off the local origin, search forms, and login, user and admin paths are never submitted; the route lets that one submission post only to the local origin. It records the error text that appeared, whether each field is tied to it (`aria-invalid`, `aria-describedby`, its label or the browser's own validation message) or only has text beside it, where focus went and whether a live region carried it (`form-error-text`). No error text (colour only, or nothing) fails 3.3.1; text not tied to its field is a lead; a new page with no error text is a lead. An email error that does not say how to correct it is a 3.3.3 lead (`form-error-suggestion`), never a failure;
  - status messages (4.1.3, leads only): on each scripted state, a MutationObserver installed before the page loads records which step ran when each change happened. Text that changed inside a live region (`role` status, alert or log, or `aria-live`) after a step is `status-message-live`, a proposed pass lead; visible text that appeared after a step outside any live region is `status-message-silent`, a lead for a person to decide (a menu or panel opening is also reported, so read it as a lead, not a verdict). Neither changes the criterion's status and neither is a root cause;
  - semantics: label in name, form labels, name/role/state. A name with a colon is read from the snapshot line YAML quotes. A list box's or combo box's own text is its options, not a visible label. No screen reader runs; Playwright's ARIA snapshot, computed from the page's markup, stands in for one.
  - Space on a button that Enter operates is a lead under 4.1.2 (`keyboard-button-space`), never a failure: Enter satisfies 2.1.1.
  - The self-test also loads a clean page that must raise no trap, change-of-context or widget-activation failure and whose links WebKit must reach: it holds an accordion that animates and ignores input as the page loads, a card that opens itself with an animation on focus, an AJAX filter that replaces its form and restores focus later, and a filter that changes the address in the same document. Its focus crops must not fail for a link at the foot of a card panel that grows by script on focus, or for a button whose hover style equals its focus style, left under the pointer by a scripted click. The failing page's mouse-only control animates too.
- **Pixel contrast:** text below 4.5:1 (3:1 large) in the rendered pixels fails 1.4.3. Border and focus-outline readings below 3:1 are leads for 1.4.11, because only a person can say whether a boundary is needed. A focus ring is read against the background beside the element; ring pixels over the element's own border (Chromium's default ring at a rounded box edge) are skipped.
- **Browser checks** propose a fail for their criterion; a person confirms it with `{"confirms": "<criterion>"}` in `manual.json`, overrides it with a review, or dismisses rows.
- **Judgment step:** every criterion still undecided gets a packet (see below).
- **People:** confirm or override proposals and decide the rest, through `manual.json`.

## Documents

`run_assessment.py` checks every document discovery found, after the browser checks; `python3 $scripts/documents.py <run folder> --project <DDEV project root>` does it alone, and `assess.py --run` then re-renders. It fetches each URL in `discovery/documents.json` from the DDEV origin only, with no environment proxy, a loopback address and redirects followed only on the same origin, and tries a network error once more. Each file is cached once under `documents/` by SHA-256, and identical files at several URLs get one result that lists them all. A later run reuses the cache; `--refetch` fetches again. Every discovered URL gets a result: checked, not checked with its type (JSON feeds, XML, anything not PDF, docx or xlsx), or fetch failed with the reason. A URL with no result stops the run.

The checks are an automated structural check, not a full PDF/UA audit, and the report says so.

| Check | Type | Reads | Criteria | Severity |
| --- | --- | --- | --- | --- |
| `untagged` | PDF | a structure tree and MarkInfo Marked true | 1.3.1 | High |
| `no-text` | PDF | `pdftotext` extracts no text (likely scanned) | 1.1.1, 1.4.5 | High |
| `encrypted` | PDF | encryption forbids extraction for accessibility, or a password is needed | 4.1.2 | High |
| `image-alt` | PDF, docx, xlsx | Figure elements without Alt or ActualText; images without `descr` that are not marked decorative | 1.1.1 | Medium |
| `title` | PDF, docx, xlsx | a title (Info or XMP) shown with DisplayDocTitle; `dc:title` in Office files | 2.4.2 | Medium |
| `lang` | PDF, docx, xlsx | `/Lang`; `dc:language` or `w:lang` | 3.1.1 | Medium |
| `form-field-name` | PDF | form fields without TU (push buttons excepted) | 4.1.2, 3.3.2 | Medium |
| `headings`, `sheet-names`, `table-headers` | PDF, docx; xlsx | no H or H1–H6 in a tagged PDF, no Heading style; default sheet names; no defined table | 1.3.1, 2.4.6 | lead |
| `pdfua` | PDF | veraPDF PDF/UA-1, only when `verapdf` is on PATH | 1.3.1 | lead |

PDFs are read by `pdf_check.py`, run with `uv run --script` so pikepdf comes from its inline dependency; without uv, PDFs are listed as not checked. `pdftotext` (poppler) reads the text.

The report gives the coverage line as "N documents checked, M with failures (from U URLs; K not checked)" and a Documents section with one entry per check, failures by severity and then leads, each listing the documents it affects (the first ten, the rest in `documents.json`) and the reasons documents were not checked. Documents never change the 50-criterion board, which covers web pages: each criterion they fail gets a lead, "N documents fail this; see Documents", in the criteria table, the worksheet and the guide. Every count comes from a claim on `documents.json`, and the URL count must equal the URLs in discovery. Up to 10 documents with failures, one per failing check in turn, go in the expert guide for a person to say whether the checker was right; that sample measures accuracy only.

## Transcripts

Each sampled page-state and browser gets `transcript.txt` and `transcript.json` beside its `evidence.json`, written by `transcript.py` (run by `run_assessment.py` after the checks, or `python3 $scripts/transcript.py <run folder>`). They are built from data the tool already collects: Playwright's ARIA snapshot of the page (`aria-snapshot.txt`, the computation `semantics.mjs` uses) and `evidence.json`. Every one is labelled "What the browser exposes to assistive technology; not recorded from a screen reader." They hold the page title; the landmarks in order; the heading outline with its levels, flagging a skipped level (h1 to h3) as a lead for 1.3.1 and 2.4.6; a link summary (count, links with no name, names that go to different places); form controls with roles, names and states; buttons; the live-region changes after each step of a scripted state (announced or silent, see status messages above); and the reading order, one line per heading, link, control and text the ARIA snapshot lists. A run made before `aria-snapshot.txt` existed gets the outline from `evidence.json` alone and says so. Transcripts decide nothing: the report's 1.3.1 and 4.1.3 rows and the expert guide's items for them link a few of them, and the heading and status leads appear in the rows.

`python3 $scripts/transcript_audio.py <run folder> --pages / /flights [--state NAME] [--browser chromium]` voices the summary of named page-states with the Kokoro voice `lib:record-demo` uses (`tts_kokoro.py`: Kokoro-82M on mlx-audio on Apple Silicon, voice af_heart), run under `uv run --script`, and writes `transcript.wav` beside `transcript.txt`. Each clip begins "Simulated reading of the page's accessibility data, not recorded from a screen reader." It is never part of the default run, and it needs the model downloaded once (a failed download stops it with that message; no audio is faked). The text stays the evidence; the audio is for explaining a finding.

## Root causes

The developer list groups defects by cause, never by criterion: one defect is one cause, even when it touches several criteria. axe violations group by rule and normalized target across pages; targets of one rule that name the same element on the same pages merge (a row-state class does not split a cause), and widget-structure rules (`aria-required-children`, `aria-required-parent`, `aria-roles`, `aria-allowed-role`) on exactly the same pages are one cause. A merged cause keeps each rule's own instance count for the criterion rows, and a widget-structure cause says what Playwright's ARIA snapshot still showed of the widget's tabs or items on a sampled page, so a structural defect is not overstated. Each snapshot row reads one control, so selection is claimed only for a browser whose reads show exactly one selected item. Browser-check failures group by check and element (role and visible text, without run-specific counters) across templates, states and browsers, with elements a check flags on one template merged into one cause there; text contrast by selector and foreground colour. Best-practice axe rules are one Low entry per rule, labelled "Advice, not a WCAG failure" and kept out of the confirmed WCAG root-cause total. Each cause carries a plain consequence, severity, pages and scripted states affected (counted separately: a page counts from its unscripted assessment), templates, an example page, evidence paths, and the matching Jira keys or a New badge. Pages affected, in causes, top barriers and criterion rows, count distinct pages: URLs that differ only in their query string (sort, filter, facet, search) are one page, and the variants are given apart ("1 page, with 48 filter, sort or search variants"). The criterion table counts out of the distinct pages crawled.

Severity uses the Velir scale: axe critical is Critical, serious is High, moderate and minor are Medium, best practice is Low. Pixel-contrast text below 3:1 is High; from 3:1 up to the threshold it is Medium. Browser-check and review causes are "Unrated until confirmed"; a person's fail, with an optional `severity`, rates them.

The first screen gives the verdict and the assessment state ("Does not conform · assessment incomplete: X confirmed failing, Y proposed failing, Z unassessed"), the counts with proposed fail, pass and not applicable apart, and the next step, in the state strip so it shows on the first screen at phone width, then the top five confirmed barriers with pages affected.

A recorded finding matches an axe cause when it names the rule and shares a page or template, or names no page, unless the component it names is a different element that axe recorded for that rule on the finding's pages, as a violation or a lead (a Terminal C badge ticket does not match the flight-time contrast cause on the same page). A best-practice entry covers its whole rule. It matches a browser or contrast cause when it shares a criterion and a keyword for the check, and either names the same page and something the cause names, or describes a shared header or footer that the cause shows on at least half the sampled templates; a ticket that names another kind of element (buttons, links, drop-downs, fields, checkboxes) than the cause's element never matches it.

## Judgment step

`run_assessment.py` ends with `judge.py prepare`, which writes `judgment/<criterion>.md` for each criterion the evidence did not decide. A packet holds the criterion's intent, a decision rule, the current leads, Jira issues for the criterion, crawl-wide facts (duplicate titles, media, forms, language and refresh inventory), browser-check and contrast tallies, and each captured page's evidence folder, crops and an evidence.json digest.

The agent running this skill decides every packet. Where the host allows, use read-only subagents grouped by principle (Perceivable, Operable, Understandable, Robust), each given its packets and the run folder, and have each return proposals rather than write files. Look at the screenshots and crops; cite them. Write `judgment/proposals.json`:

```json
[{"criterion": "1.4.13", "proposed": "fail", "confidence": "high",
  "rationale": "The Our Properties menu opens on hover and Escape does not close it.",
  "evidence": ["checks/evidence/front/1-0/chromium/popup-hover-0.png"], "pages": ["/"],
  "element": "Header Our Properties dropdown", "jira": ["MWS-482"],
  "confirm_steps": ["Hover Our Properties", "Press Escape; the menu stays open"], "severity": "High"}]
```

Write counts from the browser checks as tokens, which `judge.py apply` fills from the run's data, so a proposal reused in a later run cannot carry stale numbers: `{{rows:<check>:<result>[:<browser>]}}`, `{{combos:<check>[:<result>]}}` (distinct page-and-state combinations), `{{clean:<check>}}` (combinations where every reading passed, so "every page" claims follow the data), `{{pages:<check>[:<result>]}}` and `{{timeouts}}`. `apply` rejects an unknown or malformed token. It also rejects a rationale with a bare number of 2 or more that no token supplies, because nothing keeps it current. Criterion numbers (1.4.3), ratios (4.5:1), sizes (320px, 320-pixel, 200%), viewport sizes (390×844), issue keys (MWS-502), years and dates, a number joined by a hyphen to a capitalized word (a "24-Hour" label, unlike "48-page"), and quoted text are not counted.

`proposed` is `fail`, `pass`, `not_applicable` or `undecided`; `confidence` is `high`, `medium` or `low`. Rationale is written for a client. Evidence paths are relative to the run folder and must exist. `confirm_steps` is required for any verdict. `judge.py apply` rejects proposals for criteria the evidence already decided.

When the judgment is done, write `judgment/usage.json`: `{"model": "<exact model id>", "effort": "high", "input_tokens": 120000, "output_tokens": 30500, "wall_seconds": 754, "classified_by": "model"}`, from what the host reports. `apply` rejects a malformed file and warns on standard error when it is missing. The report's Method section says "Judgment: <model> (<effort>), N tokens, M minutes", or "Judgment: not recorded".

A proposal becomes the status "proposed", never compliant on its own. An `undecided` proposal leaves the criterion to check by hand, with the reviewer's note as a lead. A proposed fail with high confidence, pages and an element is also listed as a root cause labelled "Found by review, awaiting confirmation".

Criteria whose only evidence is a browser-check failure get no packet: their proposed fail waits for a person, and `judge.py apply` rejects a review proposal for them.

`judge.py prepare` also writes `precision-sample.md`: up to 20 reported causes, stratified by source (axe, contrast, browser check, review) in proportion to the causes each reported, at least one per source, in a fixed pseudo-random order within each. Classify each from its evidence in `judgment/precision.json` as `[{"id", "source", "verdict": "true_positive | false_positive | uncertain", "note", "evidence", "classified_by": "model | <person>"}]`; add `"carried_from": "<run>"` to a classification reused unchanged from an earlier run, and the report says how many were. The expert guide asks a person to classify up to 10 of them; the report and `report.json` `validation.precision_sample.by_classifier` give the person's and the model's counts apart. A cause classified `false_positive` is set aside on the next apply; record lasting decisions in `manual.json` `suppress`.

## Claims

The report takes each number it prints in the key places from a typed claim in `report.json` `claims`: `{id, text, kind, value, source, where}`. The kinds are count, verdict, universal, jira and browser. The places are the first-screen counts and verdict, each root cause's pages, variants, scripted states and templates, the criterion table's pages, each axe rule's instances and pages in a criterion's evidence, the coverage line and Method counts, Jira matched X of Y and the Known and Found columns, the precision sample, and what Playwright's ARIA snapshot showed of a widget in each browser. Before writing anything, `assess.py` evaluates every claim's `source` again with `claims.verify`. A source is a small query on the report's own lists (a cause's `base_pages`, `state_pages`, `templates`; a criterion's `affected_pages`; `validation.issues`) or on the run's data (the crawled URLs, the raw axe rows, the browser-check rows, the open Jira issues, `discovery/documents.json`, the results in `documents.json`). It never reads the printed value. On a mismatch, `assess.py` prints each claim that fails with what the report says and what the data gives, writes nothing, and exits non-zero. The judge's own prose is covered by the token lint above, not by claims.

## Validation against known issues

With findings marked `"source": "jira"`, the report compares its results with them. `jira_findings.py` keeps relevant issues, open and closed, and marks them `"decides": false`, so a ticket is matched and shown but never decides a criterion. A closed issue carries `"status_category": "done"`. Matching runs against all of them: a root cause matched only by closed issues shows "Regression of MWS-x?" (a possible regression for a person to confirm) in place of the New badge, and goes in section C of the draft. The counts below, matched X of Y, stay over open issues only. The reviewers who propose verdicts can see these issues, so the result is a match count ("matched 18 of 48 open Jira issues"), never the recall of an independent test. `report.json` `validation` and the Method section give: per criterion, known and found, known and missed, and new causes (4.1.1 is met by definition, so a ticket naming it is never a miss against it); matches over all open issues and over those that name a criterion; the precision sample, labelled with who classified it and its makeup by source; and the new rated causes of Medium severity or higher with their evidence. A known issue counts as found when a root cause matches it or a proposed fail cites it.

## Scoring

| Status | Only when |
| --- | --- |
| Not compliant | Confirmed evidence: an axe violation not set aside as a false positive, text below threshold in pixel contrast, an open recorded finding that decides (not Jira answer-key findings), or a manual fail, including a confirmed proposal |
| Compliant | 4.1.1 (always met under the 2023 errata); 3.1.1 with lang rules passing on every crawled page; 1.4.12, 2.1.2 or 2.1.4 with the decisive browser check passing on every sampled page in all three browsers; or a manual pass, including a confirmed proposal |
| Not applicable | The full-crawl inventory shows the content type on no page (media for 1.2.x and 1.4.2, inputs for 1.3.5, 3.3.1, 3.3.3), or a manual review says so |
| Proposed | A browser-check failure not dismissed ("proposed fail (automated, awaiting confirmation)"); for 1.4.4, 1.4.10, 1.4.13, 2.1.1 and 2.4.3 (no hidden or off-screen stop and no focus lost to the page body), browser checks that passed on every sampled page and scripted state in all three browsers, with none failing or inconclusive ("proposed pass (automated, awaiting confirmation)", because each check reads only part of the criterion); or the judgment step proposed fail, pass or not applicable; a person must confirm it |
| Needs manual check | Everything else, with its automated leads |

The verdict is "Does not conform" with any confirmed failure, "Conformance not established" while anything is proposed or still needs a manual check, and "Conforms" only at 50 of 50. Proposed verdicts are counted apart as proposed fail, proposed pass and proposed not applicable. The report shows counts, never a percentage grade. 2.4.2 never passes automatically, because only a person can judge whether a title describes its page.

## Expert guide

An accessibility expert from Velir's roster does the human review. `assess.py` and `judge.py apply` write `expert-guide.html` for them, for someone who has never seen the tool. It opens with how to use it: what the tool left for a person, a time estimate from the item count (3 minutes per proposal, 6 per open criterion, 2 per finding), what to have ready (a screen reader such as VoiceOver or NVDA, browser zoom, a 320 px window), and the reviewer's name and date, asked once. The work is grouped by page, so each page is opened once: a proposal that names one to three pages goes under the page most items share, and everything else goes in a last group tested across the sampled pages, listed once. Within a page, checks are ordered keyboard, screen reader, zoom and width, then looking and listening. Every proposal to confirm and every criterion nobody decided appears exactly once, with what to test and why, numbered steps, what pass and fail look like, the tool's proposal and confidence, its evidence as thumbnails and links into the run folder, its leads and a link to the review packet. For a browser-check proposal it lists each failing check and page, with a box to mark false positives. Each item ends with Pass, Fail, Not applicable or Can't tell, a note, and a severity for a fail.

After it, "Check the document checker" lists the sampled documents (see Documents), each with a link to the cached file and the failures reported, answered Right, Wrong or Unsure. The section before that, "Check the tool's findings", asks the expert to classify up to 10 reported root causes as real, false positive or unsure: `judge.precision_sample` applied again to the 20-cause sample, so it is stratified the same way, with the earlier classification shown.

Answers are kept in the browser as the expert works (local storage) and saved with **Download answers** as a JSON file; nothing is sent anywhere. `guide_answers.py <answers.json> <run folder>` checks the file (format, reviewer, date, known criteria, verdicts, severities, root cause ids; it names each problem and writes nothing when any is wrong), then writes to the run's `manual.json` (recorded in `run.json` or `assess-args.json`, otherwise `<run>/inputs/manual.json`, which `assess.py --run` reads): a `confirms` where the answer agrees with the proposal, a review with its own `verdict` (and `severity`) otherwise, a dismissal for each marked false positive, and nothing for Can't tell. Earlier entries are kept; one for the same criterion, reviewer and date is replaced, so running it twice adds nothing. Classified findings replace the earlier rows for those causes in `judgment/precision.json` with `classified_by` set to the reviewer; checked documents go to `judgment/documents-review.json` the same way. It then runs `judge.py apply` (`--no-apply` to skip). `apply` accepts a proposal for a criterion that a review in `manual.json` has since decided.

## Recording people's results

`manual.json`:

```json
{"reviews": [{"criterion": "2.4.2", "verdict": "pass", "reviewer": "Name", "date": "2026-11-24",
              "scope": "all templates", "note": "titles name the page and site"},
             {"confirms": "1.4.13", "reviewer": "Name", "date": "2026-11-24", "note": "reproduced in Safari"}],
 "dismissals": [{"criterion": "2.4.7", "check": "focus-pixel-difference", "page": "/path",
                 "browser": "firefox", "reason": "cross-origin iframe", "reviewer": "Name", "date": "2026-11-24"}],
 "suppress": [{"id": "axe-aria-roles-3c6e73a9", "reason": "static pagination ellipsis, no control to operate",
               "reviewer": "Name", "date": "2026-11-24"}]}
```

`{"confirms": "<criterion>"}` adopts that criterion's proposed verdict, including an automated proposed fail; add `"severity"` to rate the causes it confirms. A review with its own `verdict` overrides the proposal. A confirmed failure beats a manual pass; the run prints the conflict. A dismissal turns a browser-check failure into a lead. `notes` (`[{"id", "note", "reviewer", "date"}]`) shows a reviewer's explanation of why a root cause happens beside it (also by id or alias), such as the style that produces a low contrast; it decides nothing. `suppress` sets aside a root cause by id or alias, with a reason; it decides nothing and is listed in `report.json` `suppressed_causes`. Seed it from the precision sample's false positives. Write a reason a client could read.

`jira-links.json` records a person's decisions about ticket and cause pairs: `[{"cause": "<root cause id or alias>", "key": "MWS-525", "relation": "same" | "not_same", "by": "Name", "date": "YYYY-MM-DD"}]`. `same` forces the match, `not_same` forbids it, and both override the word matching in later runs. Pass it with `--jira-links`, or record it in `run.json` as `jira_links`; `assess.py --run` reads `<run folder>/inputs/jira-links.json` when it exists. An entry that names no cause of the run, no ticket in the findings, or another relation is listed in `report.json` `jira_links_unmatched` and printed, the way unmatched `suppress` entries are.

`findings.json` holds recorded findings such as tickets or an earlier audit: `[{"key": "PROJ-123", "summary": "...", "criteria": ["2.4.3"], "severity": "High", "status": "Open", "url": "https://...", "pages": ["/path"], "axe_rules": ["link-name"], "decides": true}]`. Closed, done, resolved, fixed and archived findings (or any with `"status_category": "done"`) never count as open and never decide a criterion; they are matched to root causes only to flag a possible regression. `"decides": false` keeps a finding out of the verdict; `jira_findings.py` sets it, with `"source": "jira"`, so the run can be validated against the tickets.

## Root cause ids

An id is the rule or check plus a fingerprint of the element, not the templates a run sampled: for axe, the selector with ids, `nth-` indexes and numbers removed; for a browser check, the element's role and name in lower case with counters removed, or "elements on <template>" when one template has several flagged elements. A different sample or crawl keeps the id. `aliases` on each cause lists the ids it went by before (the earlier template-based id, and the ids of causes merged into it), and `manual.json` `suppress` and `notes` and `precision.json` entries match on id or alias, so a recorded decision keeps working. Two causes that would share an id each get a short suffix from their own element name. `suppress_unmatched` lists entries that match no cause: the cause is gone from this run.

## Benchmark

`benchmark/` holds static pages with planted defects for the browser checks and pixel contrast, beside clean look-alikes that must not be flagged (an animated accordion, a card that animates open, a button left under the pointer, an AJAX filter, a History API filter, a delayed focus move, a name that ignores punctuation or holds a colon, a list box with option text, an in-page link that is not a skip link, a skip link to a main landmark that cannot take focus, a wide diagram, an in-flow tooltip that covers nothing, controls with the default focus ring, a skip link shown on focus, a page ending with links in closed panels, a carousel with a Pause button, a slow fade, a message that updates in place, a form with text errors tied to its fields). Two pages plant 4.1.3 leads: a results count that changes inside a status region after a filter is applied, and one that appears in a plain paragraph. The motion, flash, reload, focus-loss, hidden-focus and form-error detectors each have a planted page. `benchmark/answers.json` lists, per page, each planted defect (check, criterion, element and the evidence text that identifies it), each clean element and each planted lead (`leads`: the check reports an inconclusive row, as the 4.1.3 status-message checks do). Pixel contrast is scored as the checks `contrast-text`, `contrast-control-border` and `contrast-focus-outline`.

```bash
(cd $scripts/checks && node run.mjs --benchmark ../../benchmark --out <absolute dir>)
python3 $scripts/benchmark.py --answers $scripts/../benchmark/answers.json --run <absolute dir>
```

`run.mjs` serves the pages through the self-test's route on a loopback origin, so nothing is fetched, and decides as it does on a real site (not the self-test's stricter rules). `benchmark.py` prints true positives, false positives, false negatives, precision and recall per check, criterion and browser, with totals, names each clean element that was flagged, and writes `benchmark.json`. Each browser is scored apart; a planted defect that drew only inconclusive rows counts as a miss and a lead. The motion checks run in Chromium only (the run's `motionEngine`), so `benchmark.py` expects and counts them there alone. They watch every page-state for 6 s, so the whole benchmark takes several minutes with `--jobs-per-browser 1`.

## Before and after

Run once on the unfixed site and once on the fixed one, passing the first run folder as `--compare-to`, or compare any two runs: `python3 compare.py <before run> <after run> [--fail-on new-high]`. It writes `comparison.md` and `comparison.json` to the after run's folder (or `--out`): root causes matched by id or alias as fixed (in the before run only), new, still open and changed reach (pages, templates, severity), then criterion status changes and coverage. `--fail-on new-high` exits 1 when a Critical or High cause appears that the before run did not have. A before-only cause is fixed only when the after run looked again: an axe cause on a page the after run crawled (`discovery/crawl-list.txt`), a browser, contrast or review cause on a template or page state it sampled. Otherwise it is "not retested". A cause the after run merged into another (`merged_ids`) is listed as merged, not fixed. The comparison lists coverage beside the counts. A change in pages crawled, templates sampled or browsers means the method changed, not only the site. A change in a check between runs also reads as fixed: the comparison cannot tell a changed detector from a changed site.

## Known limits

- External stylesheets, fonts and embeds are blocked. Compare contrast and third-party content with the production design during manual review.
- Auto-discovery follows server-rendered links. JavaScript-only navigation without a sitemap or Drupal inventory entry may require an explicit crawl list.
- Templates come from Drupal body classes, falling back to the first path segment. The `--max-templates` largest templates are sampled; the rest are listed as not sampled.
- Browser-check evidence names elements by role and text, not by selector, so grouping can merge two different elements with the same text and Jira matching is deliberately strict. Recall can understate what the run found; the precision sample is the check on overstatement.
- Proposals are one reviewer's reading of screenshots and data. They are labelled as proposals everywhere and count only once a person confirms them.
- Browser checks can misfire on deliberate positive tab order, animated focus styles, cross-origin iframes and background updates. Review each failure before ticketing it, and dismiss false positives in `manual.json`.
