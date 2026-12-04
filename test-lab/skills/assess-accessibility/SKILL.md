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

Produces a verdict for all 50 WCAG 2.1 Level A and AA success criteria on a local DDEV site. Automation decides what it can prove. A judgment step reviews the captured evidence for the rest and proposes verdicts, which stay "proposed" until a person confirms them. Nothing becomes compliant because automation found nothing.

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
  [--findings findings.json] [--states states.json] [--manual manual.json] \
  [--compare-to <earlier run folder>] [--max-templates 25] [--jobs-per-browser 2] [--out <run folder>]
# decide judgment/*.md, write judgment/proposals.json (and precision.json), then:
python3 $scripts/judge.py apply <run folder>
```

`--states` takes a pages manifest whose entries carry scripted `states` (click, fill, press, wait), such as an opened and an applied filter. The browser checks, pixel contrast and evidence capture run on each state as well as on the representatives.

The run folder defaults to `<project>/analysis-reports/accessibility-<date-time>/` and contains:

| File | What |
| --- | --- |
| `report.html` | The report: coverage line, verdict, 50-criterion board, root causes to fix by severity, proposals to confirm and criteria to check by hand, detail table, method with the known-issue validation |
| `report.json` | Everything the report says, including `root_causes` and `validation`, for comparison and other tools |
| `manual-worksheet.md` | Proposed verdicts to confirm and criteria a person must decide, with steps and automated leads |
| `judgment/` | `<criterion>.md` review packets, `precision-sample.md`, `README.md`; the reviewer adds `proposals.json` and `precision.json` |
| `assess-args.json` | The reducer's arguments, so `judge.py apply` can re-render the report |
| `frog/` | Screaming Frog exports and log; `frog-result.json` holds the wrapper result |
| `discovery/` | `crawl-list.txt`, `discovery.json` with page sources and exclusions, and `documents.json` with local non-HTML URLs |
| `pages.json` | Sampled templates and reasons for choosing their representative pages |
| `inventory.json` | Per-page rendered counts for media, autoplay, motion tags, refresh, search, forms, input types, autocomplete, personal-data inputs, language attributes, access keys, PDF links and navigation landmarks |
| `issues.json` | Axe violations and incomplete leads grouped separately by rule and normalized target, with raw and distinct counts, criteria, affected pages and templates, and a third-party indicator |
| `run-meta.json` | Counts of fetched stylesheets and scripts, rendered pages with a fetched stylesheet, axe coverage and inventory coverage |
| `checks/`, `checks-selftest/` | Playwright results (`checks.json`), pixel contrast (`contrast.json`), screenshots and crops under `evidence/<template>/<page-state>/<browser>/` with `evidence.json`, and `run-meta.json` with coverage and crashes; the self-test must fail every detector first |
| `comparison.md` | With `--compare-to`: status changes, pages affected and coverage, before and after |

`--crawl-list <file>` bypasses discovery and accepts only URLs on the primary DDEV origin. Use `--search-sample <term>` to override the discovery keyword (`parking` by default), or `--no-drupal-inventory` for sitemap and link discovery alone. `--skip-crawl <frog export folder>` reuses exports that contain the required stylesheet and inventory evidence.

## What decides each criterion

- **Screaming Frog, every page:** axe-core violations of rules tagged with a WCAG 2.0/2.1 A or AA criterion. The rule-to-criterion map is `scripts/criteria.py`, because the export's Guidelines column names only a level, never criterion numbers. Best-practice rules and axe "incomplete" results become leads, never failures. WCAG 2.2-only and AAA rules are out of scope. The bulk violation and incomplete exports supply the evidence. Grouping removes target IDs and numeric variations. A grouped sample retains the original target or HTML snippet. Third-party detection uses widget markers and external frame sources when present.
- **Playwright, representative pages in Chromium, Firefox and WebKit:** Templates of 50 pages or fewer use one typical page. Larger templates add the remaining page with the highest rendered word count. Error paths, error titles and access-denied headings are ineligible.
  - keyboard: Tab traversal, traps versus focus loops, skip link, focus visibility by pixel difference;
  - layout: 200% text, 320 px reflow, WCAG text spacing;
  - interaction: hover/focus content, orientation, single-key shortcuts, context changes on focus and input;
  - semantics: label in name, form labels, name/role/state. No screen reader runs; the accessibility tree stands in for one.
- **Pixel contrast:** text below 4.5:1 (3:1 large) in the rendered pixels fails 1.4.3. Border and focus-outline readings below 3:1 are leads for 1.4.11, because only a person can say whether a boundary is needed.
- **Judgment step:** every criterion still undecided gets a packet (see below).
- **People:** confirm or override proposals and decide the rest, through `manual.json`.

## Root causes

The developer list groups defects by cause, never by criterion. axe violations group by rule and normalized target across pages; browser-check failures by check and element (role and visible text, without run-specific counters) across templates, states and browsers, with elements a check flags on one template merged into one cause there; text contrast by selector and foreground colour. Best-practice axe rules are one Low entry per rule. Each cause carries a plain consequence, severity, pages and templates affected, an example page, evidence paths, and the matching Jira keys or a New badge.

Severity uses the Velir scale: axe critical is Critical, serious is High, moderate and minor are Medium, best practice is Low. Browser-check, contrast and review causes have no axe impact; they are High and marked provisional.

A recorded finding matches an axe cause when it names the rule and shares a page or template, or names no page. It matches a browser or contrast cause when it shares a criterion and a keyword for the check, and either names the same page and something the cause names, or describes a shared header or footer that the cause shows on at least half the sampled templates.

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

`proposed` is `fail`, `pass`, `not_applicable` or `undecided`; `confidence` is `high`, `medium` or `low`. Rationale is written for a client. Evidence paths are relative to the run folder and must exist. `confirm_steps` is required for any verdict. `judge.py apply` rejects proposals for criteria the evidence already decided.

A proposal becomes the status "proposed", never compliant on its own. An `undecided` proposal leaves the criterion to check by hand, with the reviewer's note as a lead. A proposed fail with high confidence, pages and an element is also listed as a root cause labelled "Found by review, awaiting confirmation".

`judge.py prepare` also writes `precision-sample.md`: up to 20 reported causes, the widest from each source and then new ones. Classify each from its evidence in `judgment/precision.json` as `[{"id", "verdict": "true_positive | false_positive | uncertain", "note", "evidence"}]`.

## Validation against known issues

With findings marked `"source": "jira"`, the report compares its results with them as an answer key. `jira_findings.py` keeps open, relevant issues only and marks them `"decides": false`, so a ticket is matched and shown but never decides a criterion. `report.json` `validation` and the Method section give: per criterion, known and found, known and missed, and new causes; recall over all open issues and over those that name a criterion; precision on the classified sample; and the new causes of Medium severity or higher with their evidence. A known issue counts as found when a root cause matches it or a proposed fail cites it.

## Scoring

| Status | Only when |
| --- | --- |
| Not compliant | An axe violation, a browser-check failure not dismissed, text below threshold in pixel contrast, an open recorded finding that decides (not Jira answer-key findings), or a manual fail |
| Compliant | 4.1.1 (always met under the 2023 errata); 3.1.1 with lang rules passing on every crawled page; 1.3.4, 1.4.12, 2.1.2 or 2.1.4 with the decisive browser check passing on every sampled page in all three browsers; or a manual pass, including a confirmed proposal |
| Not applicable | The full-crawl inventory shows the content type on no page (media for 1.2.x and 1.4.2, inputs for 1.3.5, 3.3.1, 3.3.3), or a manual review says so |
| Proposed | The judgment step proposed fail, pass or not applicable; a person must confirm it |
| Needs manual check | Everything else, with its automated leads |

The verdict is "Does not conform" with any failure, "Conformance not established" while anything is proposed or still needs a manual check, and "Conforms" only at 50 of 50. The report shows counts, never a percentage grade. 2.4.2 never passes automatically, because only a person can judge whether a title describes its page.

## Recording people's results

`manual.json`:

```json
{"reviews": [{"criterion": "2.4.2", "verdict": "pass", "reviewer": "Name", "date": "2026-11-24",
              "scope": "all templates", "note": "titles name the page and site"},
             {"confirms": "1.4.13", "reviewer": "Name", "date": "2026-11-24", "note": "reproduced in Safari"}],
 "dismissals": [{"criterion": "2.4.7", "check": "focus-pixel-difference", "page": "/path",
                 "browser": "firefox", "reason": "cross-origin iframe", "reviewer": "Name", "date": "2026-11-24"}]}
```

`{"confirms": "<criterion>"}` adopts that criterion's proposed verdict. A review with its own `verdict` overrides the proposal. An automated failure beats a manual pass; the run prints the conflict. A dismissal turns a browser-check failure into a lead. Write a reason a client could read.

`findings.json` holds recorded findings such as tickets or an earlier audit: `[{"key": "PROJ-123", "summary": "...", "criteria": ["2.4.3"], "severity": "High", "status": "Open", "url": "https://...", "pages": ["/path"], "axe_rules": ["link-name"], "decides": true}]`. Closed, done, resolved, fixed and archived findings are ignored. `"decides": false` keeps a finding out of the verdict; `jira_findings.py` sets it, with `"source": "jira"`, so the run can be validated against the tickets.

## Before and after

Run once on the unfixed site and once on the fixed one, passing the first run folder as `--compare-to`. The comparison lists coverage beside the counts. A change in pages crawled, templates sampled or browsers means the method changed, not only the site.

## Known limits

- External stylesheets, fonts and embeds are blocked. Compare contrast and third-party content with the production design during manual review.
- Auto-discovery follows server-rendered links. JavaScript-only navigation without a sitemap or Drupal inventory entry may require an explicit crawl list.
- Templates come from Drupal body classes, falling back to the first path segment. The `--max-templates` largest templates are sampled; the rest are listed as not sampled.
- Browser-check evidence names elements by role and text, not by selector, so grouping can merge two different elements with the same text and Jira matching is deliberately strict. Recall can understate what the run found; the precision sample is the check on overstatement.
- Proposals are one reviewer's reading of screenshots and data. They are labelled as proposals everywhere and count only once a person confirms them.
- Browser checks can misfire on deliberate positive tab order, animated focus styles, cross-origin iframes and background updates. Review each failure before ticketing it, and dismiss false positives in `manual.json`.
