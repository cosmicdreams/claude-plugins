# Changelog

## 0.9.0

- A failure the base commit also has no longer holds a branch (`compare: "base"`), and an unreliable case can be set aside for at most 30 days (`quarantine`). A hold names the new failures and the next step.
- An agent's merge needs the same proof as opening the pull request, for the exact commit GitHub will merge. `post_status.py` posts a passing proof as the `test-lab/proof` commit status.
- Nightly loop health (`loop_health.py --all` and its workflow) reports failing, flaky, drifted and always-skipped tests on the target branch.
- Quick checks, proofs and gate decisions report to the loops event bus; `enroll.py` reports a Codex hook that is out of date.
- `assess-accessibility`: automatic reproduction. After the browser checks, `repro.py` runs each failing browser-check cause and each High pixel-contrast cause again with the same detector functions (`checks/repro.mjs`), only that check, on a fresh context and a settled page with the pointer parked, in each browser where it failed, up to two attempts, and records `checks/repro/<cause id>/repro.json` with the literal readings and before and after screenshots. A cause no browser reproduces becomes a lead, listed under "Did not reproduce" with its evidence; an inconclusive one stays, labelled. The benchmark gains two timing traps, and `benchmark.py` scores a run again after reproduction.
- `assess-accessibility`: a confidence model. Each root cause gets `confidence` (high, medium, low) and a reason from its source, its reproduction, cross-browser agreement and the check's benchmark precision (`benchmark/precision.json`, written by `benchmark.py --write-precision`). It orders causes within a severity, puts low-confidence causes first in the expert guide's "Check the tool's findings", and shows in the report's root-cause detail.
- `assess-accessibility`: the motion, flash and self-navigation checks run in Chromium only, because their readings do not depend on the browser engine and the six-second watch was the slowest check (6.6 s per page-state per browser). `run-meta.json` records `motionEngine`, the self-test expects the motion detectors there alone, `benchmark.py` scores them in that browser, and the report's Method says so.
- `assess-accessibility`: a transcript of what the browser exposes to assistive technology for each sampled page-state (`transcript.txt`, `transcript.json`, from Playwright's ARIA snapshot, now kept as `aria-snapshot.txt`, and `evidence.json`): title, landmarks, heading outline with skipped levels as a lead for 1.3.1 and 2.4.6, link summary, form controls and reading order, labelled "What the browser exposes to assistive technology; not recorded from a screen reader." The report's 1.3.1 and 4.1.3 rows and the expert guide link them.
- `assess-accessibility`: 4.1.3 gets leads. An observer installed before load records which scripted step ran when each change happened: a live-region update after a step is a proposed pass lead (`status-message-live`), visible text that appeared after a step outside any live region a lead for a person to decide (`status-message-silent`). Neither changes a status. The benchmark gains a live-region page and a silent-update page, and its answer key a `leads` list that `benchmark.py` scores.
- `assess-accessibility`: `transcript_audio.py <run> --pages ...` voices the named page-states' transcript summary with the Kokoro voice `lib:record-demo` uses, after a spoken "Simulated reading of the page's accessibility data, not recorded from a screen reader." Never part of the default run.
- `assess-accessibility`: a focus order map for 2.4.3. Each page-state's forward Tab stops are written to `focus-order.json` with `page-focus-order.png`, numbering each stop at its box. A stop wholly clipped by a collapsed ancestor now fails 2.4.3 like a hidden one, a stop off the page or beside the viewport is a lead, a static skip link keeping `clip: rect(0 0 0 0)` is no longer read as off-screen, focus dropped to the page body with tabbable content still ahead fails 2.4.3 (`focus-lost-to-body`), and a stop well above the previous one in the same column is a lead (`focus-order-visual-jump`) that does not block the 2.4.3 proposed pass.
- `assess-accessibility`: motion and timing checks. Each page-state is watched for 6 s with no input: content still moving after 5 s with no pause control near it fails 2.2.2 (a lead with one), more than three flashes a second over a quarter of a 341 × 256 area fails 2.3.1 (an approximation of the general flash threshold), and a page that reloads or navigates on its own fails 2.2.1. Evidence frames are kept only for findings, at half size.
- `assess-accessibility`: form error checks. Up to three local, non-search, non-account forms per page-state with a required or email field are submitted once with required fields empty and an invalid email; no error text fails 3.3.1, error text not tied to its field is a lead, and an email error with no correction is a 3.3.3 lead. The route allows that one POST to the local origin only.
- `assess-accessibility`: each check family starts at the desktop viewport (the layout checks left a phone viewport behind), a page load interrupted by the page's own reload is retried once, and `run-meta.json` coverage records each family's milliseconds.
- `assess-accessibility`: benchmark pages for each new detector with clean look-alikes; the self-test adds a motion page and a reload page that run only the keyboard, motion and form checks.
- `assess-accessibility`: the judge's bare-number lint no longer flags a number joined by a hyphen to a capitalized word, such as a "24-Hour" filter label; "48-page" style counts are still flagged.
- `assess-accessibility`: every discovered document is checked, not counted as "not assessed". `documents.py` (run by `run_assessment.py`, or alone) fetches each document from the DDEV origin only, caches it once by SHA-256 and checks each unique file: PDFs for tags, title shown, language, figure alternative text, extractable text, encryption and form-field names with pikepdf through `uv run`, plus veraPDF PDF/UA-1 as a lead when installed; docx and xlsx for title, language, image alternative text, headings, sheet names and tables. Results go to `documents.json`; the report's coverage line says how many were checked and how many fail, a Documents section lists one entry per check with severity, each criterion gets a lead without changing the board, and the counts are claims. The expert guide adds up to 10 documents, one per failing check, to confirm the checker's accuracy.
- `assess-accessibility`: each run writes `expert-guide.html`, a self-contained guide for the accessibility expert who reviews it by hand: how to use it with a time estimate, work grouped by page so each page is opened once, and for every proposal and undecided criterion what to test and why, steps, pass and fail, the tool's proposal, evidence thumbnails and a fill-in (pass, fail, not applicable, can't tell, note, severity). Answers save in the browser and download as JSON; `guide_answers.py` turns them into `manual.json` reviews, confirmations and dismissals, merges without losing entries, and runs `judge.py apply`. `manual-worksheet.md` stays. The report's next step points at the guide.
- `assess-accessibility`: the guide's "Check the tool's findings" section has a person classify up to 10 of the precision sample; their rows go to `judgment/precision.json` with `classified_by` set to them, and the report gives the person's and the model's counts apart ("A person (2) and a model (18) classified …"). `judge.py apply` no longer rejects a proposal for a criterion a person has since decided in `manual.json`.
- `assess-accessibility`: Jira matching runs against closed issues too. `jira_findings.py` keeps closed, relevant issues marked `"status_category": "done"`; a root cause matched only by closed issues shows "Regression of MWS-x?" instead of New (`regression_of` in `report.json`, two new claims for the New and regression counts), and the validation counts (matched X of Y open) stay over open issues. A `jira-links.json` (`--jira-links`, `run.json` `jira_links`, default `<run>/inputs/jira-links.json`) of `same` and `not_same` cause-and-ticket links overrides the word matching; entries that match nothing are reported.
- `assess-accessibility`: `assess.py` and `judge.py apply` write `proposed-jira-issues.md`, a draft (never filed) of the root causes with no open Jira match: confirmed failures, awaiting confirmation, possible regressions and best-practice advice, each with summary, criteria, severity, sample page, reach from the claims, evidence and steps to reproduce.
- `assess-accessibility`: four benchmark false positives fixed. `control-name-role-state` reads a name with a colon from the YAML-quoted snapshot line; `first-stop-skip-link` fails only a real skip link (by its text or a main-landmark target) and treats another in-page link at the first stop as a lead, and accepts a skip link whose next Tab lands in its target; the focus-outline reading skips ring pixels over the element's own border, so Chromium's default ring is no longer 2.1:1; `visible-label-in-name` no longer takes a list box's options as its label. On the benchmark false positives go from 24 to 1.
- `assess-accessibility`: 200% text fails on text newly cut off by an overflow-hidden box, reflow fails when text in an ordinary box scrolls sideways at 320 px, and hover or focus content fails when Escape leaves it open over other content; other cases stay leads. Benchmark recall for 1.4.4, 1.4.10 and 1.4.13 goes from 0 to above 0.
- `assess-accessibility`: 1.4.4, 1.4.10, 1.4.13, 2.1.1 and 2.4.3 become "proposed pass (automated, awaiting confirmation)", never compliant, when their browser checks passed on every sampled page and scripted state in all three browsers with none failing or inconclusive. SKILL.md no longer lists 1.3.4 as decided automatically; the code never did.
- `assess-accessibility`: benchmark pages for a broken skip link, a working skip link, a wide diagram and an in-flow tooltip; the text-resize and animated-card pages no longer overflow at 320 px by accident.

- `assess-accessibility`: a benchmark of 14 static pages in `benchmark/` with planted defects and clean look-alikes, and an answer key. `run.mjs --benchmark <dir>` serves them through the self-test route; `benchmark.py` scores `checks.json` and `contrast.json` against the key with true and false positives, misses, precision and recall per check, criterion and browser, and writes `benchmark.json`.
- `assess-accessibility`: the focus-visibility crop moves the pointer off the element and waits for the element and its ancestors to stop animating (2.5 s cap) before it compares focused and blurred pixels. The two false positives in the Massport 2146 precision sample (a card still animating open, a button left hovered by a scripted click) no longer fail on the benchmark or the self-test, in all three browsers.
- `assess-accessibility`: a claim ledger. `report.json` `claims` holds each number and fact the report prints in its key places (first-screen counts and verdict, root-cause reach, criterion pages, per-rule axe instances, coverage, Jira matches and the Found column, the precision sample, widget selection by browser), and the renderer prints the claim's text. `assess.py` re-evaluates every claim from the report's lists and the run's own data and, on a mismatch, writes nothing and exits non-zero. The Massport 2146 report carries 218 claims, all verified, and renders byte-identical HTML.
- `assess-accessibility`: `compare.py` no longer counts a cause as fixed when the after run did not look for it. A before-only cause on a page the after run did not crawl, or on templates and page states it did not sample, is "not retested"; a cause merged into another in the after run is "merged". A criterion that changed to `proposed` no longer crashes the markdown. On Massport 1559 against 2146: 42 fixed becomes 39 fixed and 3 merged.
- `assess-accessibility`: root cause ids no longer depend on the templates a run sampled. A browser-check id is the check plus the element's normalized role and name; each cause lists its earlier ids in `aliases`, and `manual.json` `suppress` and `notes` and `precision.json` entries match on id or alias. On the Massport runs 1559 and 2146, shared ids go from 49 to 55 of 56.
- `assess-accessibility`: `compare.py <before run> <after run> [--fail-on new-high]` matches root causes by id or alias into fixed, new, still open and changed reach, writes `comparison.md` and `comparison.json`, and exits 1 on a new Critical or High cause. `run_assessment.py --compare-to` writes both files.
- `assess-accessibility`: a run records its own state. `run_assessment.py` writes `run.json` with the reducer's inputs and a manifest of the tool commit, Screaming Frog, axe, Playwright and browser versions, config and crawl-list hashes, DDEV project and site commit. `assess.py --run <folder>` re-renders from it with the proposals, precision file and run date the run already has, so a re-render no longer drops proposals or resets the date to today. `judge.py apply` uses it.
- `assess-accessibility`: `run-meta.json` records wall time per stage. The judging agent writes `judgment/usage.json` (model, effort, tokens, wall time); `apply` warns when it is missing and the report's Method section shows the cost or "not recorded".
- `assess-accessibility`: `judge.py apply` rejects a proposal rationale that types a count (a bare number of 2 or more) instead of using a run-data token.

## 0.8.0 — 2026-11-24

- New `assess-accessibility` skill: a WCAG 2.1 Level AA assessment of a local DDEV site.
  - Screaming Frog crawls every page with JavaScript rendering and axe-core, through the shared wrapper and DDEV guard.
  - Playwright runs keyboard, focus, zoom, reflow, text-spacing, hover, orientation and shortcut checks on one page per template in Chromium, Firefox and WebKit, after a self-test that must fail every detector.
  - All 50 A and AA criteria get a verdict: not compliant, compliant, not applicable, or needs manual check.
  - A criterion passes only on evidence that decides it; the score reports proven criteria, never a percentage of automated checks.
  - Also: a manual-check worksheet, `manual.json` reviews and dismissals, recorded findings, and a before/after comparison.

## 0.7.0 — 2026-11-24

- New shared scripts for local-only site scanning with Screaming Frog SEO Spider, used by the SEO and accessibility skills (see `scripts/frog/README.md`):
  - `scripts/ddev_guard.py` takes the scan target from `ddev describe -j`, starts a stopped project, and refuses any URL that isn't on that project's DDEV host.
  - `scripts/frog/frog_crawl.py` runs Screaming Frog headless with a committed partial JSON config, the schema Screaming Frog's MCP server documents. It requires external crawling off. Text-only crawls run in a macOS sandbox that allows only loopback connections. JavaScript-rendering crawls first pass a local self-test proving the config renders and requests nothing off-site. The script checks the effective config from Screaming Frog's log and the crawl's finish state, fails when any requested export file is missing, and also wraps crawl comparison.

## 0.6.0 — 2026-11-11

- Removed the `accessibility-scan` skill and the `perf-measure --a11y` flag that passed through to it. No session used the skill, and its replacement will build reporting into the run. The skill remains in git history.

## 0.5.1 — 2026-11-09

- `perf-measure` carries the hyperfine guidance that lived in the removed `lib:hyperfine`: when to add `--warmup` or change `--min-runs`, how to compare two commands, and the one-standard-deviation noise rule.
- `perf-measure` and `accessibility-scan` no longer point to `lib:lighthouse`, `lib:hyperfine` and `lib:pa11y`, which lib 2.0.0 removes.

## 0.5.0 — 2026-11-06

- New `references/benchmark-checklist.md`, adapted from pstack (Lauren Tan, MIT): vet a performance number for limiter, tuning, limits, errors, reproducibility, relevance and whether the work happened, and lead the report with a verdict. `perf-measure` links it and now takes the median of at least 5 runs.

## 0.4.0 — 2026-09-29

- Add `accessibility-scan` and `perf-measure`, moved from the retired improve plugin. Score tuples feed `research-lab:experiment`.

## 0.3.0

Adds TypeSafe's Jev model as an optional first pass over the ingest triage.

- `scripts/triage_cases.py` asks one Choice per manual test case over the bucket table in `skills/ingest`. Confident answers (confidence at or above 0.8, a starting point) are used; uncertain ones, and every case when `TYPESAFE_API_KEY` is absent or `JEV_DISABLED=1`, are handed back for the agent to classify exactly as before. Every verdict records its source, model version, confidence, and threshold.
- `scripts/jev_client.py` — the shared standard-library client, copied verbatim across plugins; `admin/scripts/check-jev-client-copies.sh` fails if the copies diverge.
- `tests/test_triage_cases.py` — offline tests with a fake transport.

## 0.2.1

Rebuilds the test data factory on Playwright instead of a shell-out.

The 0.2.0 factory drove `drush`, because that is what the source review saw and praised by name. That optimised for recognition over transferability, which is the wrong trade for a standard whose whole claim is that it outlives any one stack — and the reviewer's own team is not on Drupal.

- `factories/content.ts` is now built on `APIRequestContext`. It is portable to any system with an HTTP write interface, runs in-process so a failed setup appears in the Playwright trace rather than a swallowed stderr, and sends structured data instead of generating source.
- That last property retires a class of defect rather than mitigating it. With nothing interpolated into another language there is nothing to escape, so the apostrophe that silently greens a suite cannot occur. `phpString()` is a patch for a problem this approach does not have.
- Factories are exposed as a fixture. A spec that builds its own factory builds its own credentials, which is the shared-layer anti-pattern in disguise.
- `global-teardown.ts` sweeps over the same request context, so the orphan sweep needs no shell and no platform tooling on the machine running the suite.
- `factories/drush.ts` survives as the documented escape hatch, warranted in two cases only: no write interface reachable over HTTP, or an operation the interface deliberately does not expose. It still carries the two rules that apply once you do shell out — escape everything interpolated, refuse an unnarrowed destructive verb.
- Define "factory". It manufactures the content a spec acts on; it does not generate tests. The plugin's job is generating tests, so the two senses of the word sat one directory apart with nothing distinguishing them.


## 0.2.0

Closes the gap between what the methodology asserts and what the scaffold actually demonstrates. Every rule the document claimed now has runnable code behind it, and the two rules that prose cannot enforce are enforced.

### The scaffold is now a working tree

- Restructured `references/scaffold/` to mirror the `tests/e2e/` layout it advertises. Previously the files sat flat while the documentation described a directory tree, so copying it as instructed broke every import.
- Added the factory layer, which the methodology called the strongest part of a mature suite and the scaffold omitted entirely: `factories/drush.ts` with `phpString()` escaping and a `drush()` wrapper that refuses an unnarrowed destructive verb, and `factories/content.ts` returning typed handles that carry their own `cleanup()`.
- Added `global-teardown.ts` (the orphan sweep), `global-setup.ts` (session capture, a no-op against shared environments) and `COVERAGE-GAPS.md`. All three were listed in the scaffold tree and none of them existed.
- Added a worked spec under `slices/` showing the case identifier in filename and title, `test.step()` throughout, tags actually applied, and a factory-created page disposed in a `finally`.
- The scaffold typechecks under `strict` with no `any`.

### Two rules moved from prose to enforcement

- `support/check-tags.mjs` fails the build on a tag defined in `TAGS.md` and applied to no spec, and on a tag applied and never defined. A tag documented and unused was one of the two defects in the source review, and it is the one an author under deadline commits while believing they are being thorough.
- `TAGS.md` now admits a tag only once a spec applies it. The remaining tags sit in a catalogue below the table until something needs them.

### Fidelity fixes

- Every rule in `references/methodology.md` is marked `[review]` or `[project]`, separating what the Velir head of Quality Assurance actually said from conventions added since. Several rules — the class-suffix convention, the animation polling, the traceability mechanism and four of the five tags — were presented as his and were ours.
- The factory section now leads with the four portable rules (one central adapter, typed handles with cleanup, escape everything interpolated, guard destructive commands) and demotes `drush()` and `phpString()` to the worked Drupal example. The standard is a Playwright standard; it was reading as a Drupal one.
- The locator guidance is now ordered and complete: role and accessible name, then a stable authored hook such as `data-component-id`, then a theme class as a commented compromise, never a generated hook. `ExampleComponent.ts` follows its own advice, which it previously did not — it was comment-first and cascading-style-sheet-second.
- `references/` paths in both skills are anchored to `${CLAUDE_PLUGIN_ROOT}`. A bare path resolved against the consumer project, where the methodology is not, so the standard the skill exists to enforce could silently never load.

### Corrections

- `base.fixture.ts` decides locality by parsing the hostname rather than matching text anywhere in the URL. `https://example.com/?next=localhost` and the host `project.ddev.site.example.com` both passed the old test, either of which hands a stored editor session to a shared environment.
- `test-lab:automate` requires `test.step()` throughout, matching the methodology. It previously required it only for tests with more than one phase, so the two documents disagreed.
- `test-lab:ingest` gains a delivery gate: run the full suite, keep `playwright-report/`, and deliver it with the code. The campaign previously ended on a count of cases, with no evidence the suite had ever been run.


## 0.1.1

Closes four fidelity gaps against the source review.

- The success criterion the review closed on - maintainable by someone who was not there when it was built - now opens the methodology, so the rules below it read as means rather than preferences.
- Traceability section: the case identifier belongs in the filename as well as the test title. Grepping for a case number has to find the spec.
- Component and Page class suffixes stated rather than implied.
- Shared helpers live in `factories/`, with the environment wrapper alongside them, which is what makes the first anti-pattern legible.

## 0.1.0

Initial release.

- `test-lab:automate` — convert one user story, workflow, or manual test case into a Playwright spec, including a required red check that proves the assertion can fail.
- `test-lab:ingest` — pull a corpus out of a test management tool, triage what is automatable, and drive `automate` across it.
- `references/methodology.md` — the authoring standard, derived from a Velir head of Quality Assurance review of a real Drupal suite in May 2026.
- `references/sources/testrail.md` — the TestRail adapter, including the project-membership and credential-shape traps that cost a day to find.
- `references/scaffold/` — a working Page Object Model skeleton, fixture, and tag catalogue.
