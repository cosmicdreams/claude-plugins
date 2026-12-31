# Verify a change locally

Run the verifier from this plugin checkout with Python 3.10 or newer on macOS or Linux. Give it a reviewed profile, the actual target branch and any directory within the candidate checkout.

```sh
python3 test-lab/scripts/verify_change.py --tree "$project" --base "$base" --profile "$profile"
```

The runner combines paths changed from the merge base to HEAD with local changes against HEAD and untracked files. Reverting a fix locally still runs its checks. A dirty checkout cannot earn a passing receipt. It runs in profile order and stops on the first unsuccessful check after collecting any configured browser logs. Run inexpensive prerequisites first. Correct the cause, then repeat the same command. Every attempt gets its own private directory under `~/.local/state/test-lab/runs/`. Recheck a saved attempt by adding `--verify "$directory"`. This reads evidence without running the project checks again.

## Write a profile

Treat a profile as executable code. Review commands and working directories before running it. Keep client profiles, fixtures and reports private. Arguments appear in proof files. Never pass secrets in them.

```json
{
  "checks": [
    {
      "name": "Project standards",
      "kind": "command",
      "paths": ["docroot/modules/custom/*"],
      "argv": ["ddev", "exec", "vendor/bin/phpstan", "analyse", "--no-progress"]
    },
    {
      "name": "Anonymous catalog",
      "kind": "playwright",
      "paths": ["docroot/modules/custom/catalog/*"],
      "cwd": "tests",
      "argv": ["./node_modules/.bin/playwright", "test", "--project=public", "catalog.spec.js"],
      "cases": ["public/Anonymous visitor sees published products"],
      "timeout": 30,
      "hint": "Inspect the first failed assertion and saved trace"
    }
  ]
}
```

Set the project's local site and role using its own configuration before running. Each path uses case-sensitive Python fnmatch against the full repository-relative path, so a star also matches slashes. Renames count as removal and addition. The literal `{base}` in an argument expands to the merge-base commit. Commands run directly, without shell expansion. Timeout defaults to 60 seconds per check. Avoid detached processes. A timeout kills the local process group but cannot guarantee cancellation of work already dispatched to a container.

| Kind | Required evidence |
|---|---|
| preflight | Zero exit permits the next check. Exit 2 reports unavailable evidence. A line beginning `UNVERIFIED \| ` may be echoed to the terminal. |
| command | Successful exit. Like preflight, this alone cannot establish behavior. |
| assert | Zero exit and standard output matching the nonempty `expect` string after trimming outer whitespace. |
| junit | Zero exit, clean JUnit XML on standard output and an exact nonempty `cases` list of `classname/name` values. Use a project wrapper if the test launcher mixes diagnostic text into the report. |
| playwright | Zero exit and an exact nonempty `cases` list of `project/title` values, including any setup dependencies. Choose unique titles. A skipped, retried or expected-failure case cannot certify success. |

For visual checks, capture references separately on the reviewed base. Pin each reference and other ignored fixture files in the check's `inputs` object, mapping paths relative to the checkout to lowercase SHA-256 hashes. Obtain hashes from the base before running the candidate. The runner does not discover fixture dependencies. It disables snapshot updates, requests structured results and retains failure traces in the run directory. Check the project's own configuration for snapshot suppression. Traces and reports may contain private data.

### Compare with the base commit

A branch should not wait for failures it did not cause. Set `"compare": "base"` on an `assert`, `junit` or `playwright` check, then run the profile once on the commit the branch started from, with `--all`:

    python3 -I scripts/verify_change.py --tree <base checkout> --profile <profile> --base HEAD --all

That first complete run is what the commit's branches compare with. A failing case is excused only when the base failed the same case in the same way: the same rendered image, the same error text once hosts, folders and timings are removed, or for `assert` the same output. Nothing is excused when a case was skipped or missing, when every case failed, or when the tool itself broke. The receipt names the base run and is judged again at delivery, so editing that evidence refuses it.

Build both sites from the same database copy. For pages, keep the references per base commit and record them from the base site, not from the branch.

A case that is unreliable on its own can be set aside: `"quarantine": [{"case": "visual/home @ desktop", "until": "2027-01-20", "why": "height varies between runs"}]`. The end date is at most 30 days away. After it, the case holds work again.

### Quick checks after each edit

A check may list the events it runs on: `"on": ["ready"]` (the default) for the full proof, `["edit"]` for quick feedback after the agent edits a matching file, or both. Edit checks must be `command` or `preflight` checks without `{base}` or `{evidence}`. A preflight that does not pass on edit stops the remaining edit checks and says so without blocking, so a stopped environment is neither started nor reported as a failure. Note that `ddev exec` starts a stopped DDEV project, so put a running-status preflight before any edit check that uses it. An edit-only check may use `{file}`, which expands to the edited file's repository-relative path, for example to lint just that file. Only ready checks run in `verify_change.py` or count towards coverage.

In an enrolled workspace, the `quick_check.py` PostToolUse hook runs the edit checks that match the edited file, in profile order, within a 20 second budget. A failure goes back to the agent with the check's hint and the end of its output. A check over budget is skipped and named. A pass is silent. The hook never writes a receipt, so it cannot replace the full proof the gate requires. It reads the same reviewed profile as the gate and refuses one whose digest changed. On DDEV with Mutagen, make `ddev mutagen sync` the first edit check, or the container checks stale files. The hook covers Claude Code edit tools; Codex edits are not yet covered.

## Interpret the result

| Exit | Meaning |
|---|---|
| 0 PASS | Clean checkout, every changed path matched a declared behavior check and all selected checks passed. Applies only to the profile's assertions. |
| 1 FAIL | A check returned failure or an asserted value differed. Inspect the numbered logs for the underlying cause. |
| 2 UNVERIFIED \| No checks selected, unavailable evidence, malformed result, changed checkout, missing tool or timeout. |
| 3 PARTIAL | Selected checks passed but the tree was dirty or paths lacked behavior checks. |

Keep evidence outside the project. The receipt records the runner and profile hashes, checkout, target, merge base, commands, durations and log and artifact hashes. It detects drift in recorded inputs. It cannot attest to the state of a database, a running site, unlisted fixtures or the trustworthiness of a writer who can replace the entire receipt. It does not authorize a merge or deployment.

## Exercise the runner

```sh
python3 -B -m unittest discover -s test-lab/tests -v
```

Set `TEST_LAB_PLAYWRIGHT` to an installed `@playwright/test` package directory to include the local Chrome replay. It uses a temporary checkout, synthetic page content and offline browser mode. Without that variable the replay is skipped. The checkout tests need two local revisions.

The historical Drover replay uses commit `ce04c490` and its parent in a disposable local clone. It keeps the mixed-log regression test fixed, swaps only the reporting code and requires failure, success, then failure again. The successful attempt must also pass offline receipt verification. A shallow checkout without that history skips this test.

## Reuse Drupal checks across tickets

Use `drupal_profile.py prepare` for projects with a linked worktree, a running DDEV site, a project check command, a JUnit suite and a Playwright test that saves a screenshot. Preparation reads local files and Git state. It writes a new reviewable profile outside the tested checkout and executes no profile commands. Keep all three files private.

```sh
python3 -B test-lab/scripts/drupal_profile.py prepare --tree "$project" --base "$base" \
  --shared "$private/project.json" --ticket "$private/ticket.json" \
  --output "$private/review.json"
python3 -B test-lab/scripts/verify_change.py --tree "$project" --base "$base" \
  --profile "$private/review.json"
```

Review the output between commands. Reuse the same output for reruns until the ticket, checkout, checks or pinned inputs change. The generator refuses to overwrite a reviewed profile.

Start with an existing trusted profile. Move the common project checks in order into `checks` and one Playwright check into `browser`. Remove their `paths` fields. The generator supplies the project identity check and the begin and end log checks. Include the actual site, dependency, isolation and cold-start checks your project needs in the shared checks. It never adds a cache reset automatically. The following example needs real case names and file digests.

```json
{
  "checks": [
    {"kind":"command", "name":"Project checks", "argv":["ddev","exec","vendor/bin/phpstan","analyse","--no-progress"]},
    {"kind":"junit", "name":"Unit suite", "argv":["ddev","exec","vendor/bin/phpunit","--testsuite","unit","--no-output","--log-junit","php://stdout"], "cases":["Example/testRoute"]}
  ],
  "browser": {
    "kind":"playwright", "name":"Visitor sees the page",
    "argv":["tests/node_modules/.bin/playwright","test","--config","tests/playwright.config.js","route.spec.js"],
    "cases":["mobile/route"], "artifacts":["*/mobile.png"],
    "inputs":{"tests/route.spec.js":"replace with the reviewed digest","tests/playwright.config.js":"replace with the reviewed digest"}
  }
}
```

The browser test must use `process.env.TEST_LAB_ORIGIN` for the local site, assert the expected outcome and save its screenshot in the test output directory. Check the intended role explicitly. The generator sets the origin using the checked DDEV name. In command arguments, `{project}` and `{branch}` are whole argument substitutions. Embedded script text is left alone.

A ticket file supplies the project name, branch and reviewed path patterns. Use optional `before` for cheap regression checks and `after` for independent comparisons such as paired deployment evidence. Both use the standard check format. Omitted paths inherit the ticket patterns. Explicit paths must be a subset. All requested checks must match at preparation time. Add a ticket-specific behavior check when the shared page and unit cases do not prove the change.

```json
{
  "project": "example-route",
  "branch": "fix/route",
  "paths": ["docroot/modules/custom/example/src/Controller/Route.php"]
}
```

Use the generated file as the pinned profile for the delivery gate. It is a snapshot of the reviewed plan. It does not read later edits to the source files. Regenerate and review when the plan changes. Shared checks run for every declared path, so matching all changed files alone cannot establish adequate coverage.

## Local Drupal verification

Use the project's existing DDEV configuration and isolation rules. Start with a trusted local site, prepared database and an explicit expected version. The optional `test-lab/scripts/drupal_probe.py` helper reads a running project. It never imports configuration, changes a database schema or starts a site. Bootstrapping a site can itself produce log entries.

For projects using Drupal Purge, confirm isolation from the running services before exercising a local copy. An empty list in a settings override can leave configured purgers in place, and processors can default to enabled. Check both lists in DDEV against the intended local policy. For a disposable site with external purging disabled, this check should print two empty arrays.

```sh
ddev drush php:eval 'var_export([\Drupal::service("purge.purgers")->getPluginsEnabled(), \Drupal::service("purge.processors")->getPluginsEnabled()]);'
```

Keep overrides local and pin the settings file in the profile. A check that renders a component with another checkout's runtime verifies that component in the specified runtime only. Require a separate live route check against the candidate site for release proof.

Use the following commands as argument arrays in your profile. Replace the project name, version and script path with local values. Pin the helper in `inputs`. The runner expands `{evidence}` to the private directory for this attempt. Files written at its top level are hashed with the receipt.

1. Use `python3 /path/to/drupal_probe.py --project example site --site sites/default --database db --version 11.5.0` as an assertion expecting `site state matches`. The probe checks the checkout, primary address, bootstrapped site, database, version, pending updates and configuration status. Use `--drift` with a reviewed JSON object mapping known configuration names to exact Drush states. This checks names and states only. Rehearse deployment separately to compare actual values.
2. Run the project's changed-file checks. For PHPUnit, a tested argument list is `ddev exec vendor/bin/phpunit -c phpunit.xml.dist --testsuite unit --fail-on-empty-test-suite --no-output --log-junit php://stdout`. Specify the reviewed case names, including data sets, independently of the candidate.
3. Use `python3 /path/to/drupal_probe.py --project example begin {evidence}` as a preflight immediately before the browser check. Keep begin, browser and end on the same selection patterns. The project must have the default database logging table and timestamped web logs.
4. Have the test write a screenshot to its Playwright output directory. Set `"artifacts": ["*/mobile.png"]` on the browser check to require a nonempty file. Name only files the test writes on every run. Playwright writes snapshot diffs, failure screenshots and traces only when a case fails, so a pattern such as `**/*.png` on a plain `toHaveScreenshot` suite blocks every passing run. Such a suite needs no `artifacts`: the passing comparison is the evidence. Assert the actual outcome too. A visible image element can still have zero decoded width. After taking the screenshot, check the rendered page for diagnostics too. The server log can be clean while the visitor sees an error.
5. Use `python3 /path/to/drupal_probe.py --project example end {evidence}` as an assertion expecting `no new runtime errors`. It checks for new watchdog entries of severity 0 through 3 and fatal errors in the web log since begin. The window covers the whole local site. Isolate other activity. Missing cursors, log rotation beyond the last 2,000 lines and malformed totals prevent verification. To collect diagnostics even when the browser fails, put this assertion immediately after the browser check with identical paths and set `"observe_after": "browser check name"` to its exact name. Both verdicts are recorded. The original browser failure remains the primary result and later checks are skipped. If the browser passes, the log assertion must also pass.

For English Drupal pages, pin the optional `scripts/drupal_page.cjs` helper in the browser check's inputs. Call it after the expected page content has loaded. It checks visible English runtime messages and Drupal's generic error text. Adapt the checks for other languages or pages that intentionally display diagnostic examples.

```js
const { checkRenderedDiagnostics } = require('/path/to/test-lab/scripts/drupal_page.cjs');
checkRenderedDiagnostics(await page.locator('body').innerText());
```

Run `node --test test-lab/tests/drupal_page.test.cjs` to exercise the matcher. Test both a cold page and a repeat visit when a warning only appears during initialization.

### Shorten the feedback cycle for compile-time diagnostics

When a cold page reveals a compile-time deprecation, try reproducing it on the installed file in DDEV. A syntax check can exit successfully while printing a warning. Require the exact clean output. Keep the browser assertion in the full profile to catch diagnostics from other files and runtime behavior.

```json
{
  "name": "Installed processor compiles without diagnostics",
  "kind": "assert",
  "paths": ["composer.json", "composer.lock", "patches/example.patch"],
  "argv": ["ddev", "exec", "php", "-d", "error_reporting=-1", "-d", "display_errors=1", "-l", "docroot/modules/contrib/example/src/Processor.php"],
  "expect": "No syntax errors detected in docroot/modules/contrib/example/src/Processor.php"
}
```

Confirm the warning appears on standard output before relying on this check. Apply the patch through the project's dependency manager and verify the installed source again. Pin the installed file in the reviewed delivery profile if it is ignored by Git. For first-visit failures, a Drupal cache rebuild can leave compiled code in memory. In a disposable DDEV project, verify the project name, path and branch before restarting its web workers. A repeat visit alone can hide the original failure.

For MySQL or MariaDB only, an explicitly reviewed `--known-error` digest on the end command classifies an exact environment diagnostic as PARTIAL. It never makes that diagnostic pass. The digest is SHA-256 of the database expression `CONCAT_WS('|',type,severity,message,variables)`. Any unfamiliar error still fails. Keep digests private and investigate the cause before adding one.

These probes do not verify remote environments, content parity, alternate database prefixes, or configuration changes caused by a future deploy. A clean log window covers only observed requests. The verifier cannot establish that a missing route was exercised.

## Paired deployment checks

For core updates, compare what both revisions actually do to one database snapshot. A list of changed files cannot separate existing drift from the effect of an upgrade.

Use a trusted Drupal worktree with a local MySQL DDEV project and an empty default database named `db`. The capture script imports a snapshot locally and runs the ordered Drush steps twice. It reads active configuration from all collections and hashes it inside Drupal with the file storage encoder. Only names and digests are returned by the inventory command. Keep the snapshot, inventories and raw command logs outside source control. Use only disposable sibling worktrees with distinct project names, dependencies installed, outbound integrations isolated and the correct site selected.

Review the actual project deployment procedure first. Repeat `--step` in order using `updatedb`, `config:import`, `cache:rebuild` or `deploy:hook`. The example is illustrative. The comparison rejects differences in recorded steps across the four captures. Historical inventories without steps can only be compared with other historical inventories. If a project needs additional operations, use its own private rehearsal procedure and report what this check cannot prove.

Set `scripts` to the absolute path to this plugin's scripts directory. Set `snapshot` to a private local backup, `inventory` to a new private directory and `sha` to the expected SHA-256 of the backup. From the clean base checkout use the following command with the full reviewed base commit. Repeat in the clean candidate checkout with its own project name and revision, the same paths and digest, and role `candidate`.

```sh
python3 -B "$scripts/capture_deploy.py" --project "$project" --site sites/default \
  --revision "$revision" --role base --snapshot "$snapshot" --sha256 "$sha" \
  --step updatedb --step config:import --step cache:rebuild "$inventory"
```

From the root of the candidate checkout, compare the four captured inventories. Select the configuration directory for that site. Repeat `--protect` for each environment-owned object that must survive unchanged. The report path must be new.

```sh
python3 -B "$scripts/compare_deploy.py" --base "$base" --snapshot "$sha" \
  --config config/default --protect example.environment.yml \
  --report "$inventory/result.json" "$inventory"
```

The comparator compares exported bytes, including ordering and serialization. It checks that both sites began with identical configuration, that each second rehearsal started where the first finished and that it made no further change. It compares the two final states against the Git diff, including deletions. A changed protected object, unexpected difference, incorrect final value or unstable second run fails. Shared drift and exports with no observable effect require review. Incomplete or incomparable evidence returns UNVERIFIED. Keep protected settings out of the repository even when a rehearsal passes.

For repeated offline checks, put the comparison in an `assert` step expecting `paired deploy matches`, use `{base}` for the base and `{evidence}/comparison.json` for the report, and pin the four inventories and script via `inputs`. Checksums establish consistency with a reviewed snapshot and artifacts. They do not authenticate the writer, validate content outside the captured configuration, or prove that a remote rollout is safe.

## Gate a pull request locally

The opt-in hook in `hooks/hooks.json` calls `hooks/proof_gate.py` before a direct `gh pr create` or a `pull_request_create` tool event. It returns 2 to refuse and 0 to continue. It never runs the checks, pushes, posts or grants permission to publish. Plain pushes are outside this gate.

The simple way in is `test-lab:enroll`, which runs `scripts/enroll.py`. It writes a project `default`: one reviewed profile for every branch in the workspace, an optional `bases` list of allowed targets, and the `reference` checkout. For a branch without its own entry, the gate finds that branch's single checkout in the workspace and uses the latest receipt for exactly that checkout, commit, target, profile and runner (`verify_change.py --verify latest`). `enroll.py unenroll` and `enroll.py status` opt out and list. Every write keeps a timestamped backup of the policy.

Per-branch entries still work and take precedence. In a host that loads this hook, enroll an outer workspace in the private file `~/.config/test-lab/projects.json`. Use canonical absolute paths. The key contains the sibling worktrees. An enrolled workspace refuses unlisted branches. Direct GitHub creation commands that name an enrolled repository from outside its workspace are refused. A missing policy file disables the hook.

```json
{
  "/Users/example/Sites/site": {
    "repo": "example/site",
    "branches": {
      "feature/change": {
        "tree": "/Users/example/Sites/site/worktrees/change",
        "base": "release/next",
        "profile": "/Users/example/review/site.json",
        "sha256": "replace with the reviewed profile digest",
        "receipt": "/Users/example/.local/state/test-lab/runs/replace-me"
      }
    }
  }
}
```

1. Review the profile for the whole ticket, including the candidate site, role, assertions, screenshot and log checks. An isolated component replay alone is insufficient. Pin the reviewed profile digest from `shasum -a 256 "$profile"`. Keep policy outside the checkout.
2. Refresh the origin tracking refs and run the verifier with `--base refs/remotes/origin/release/next`. Recheck the latest result with `--verify "$directory" --delivery`. After reviewing the result, set `receipt` to that attempt's directory.
3. For GitHub CLI, run from the candidate tree with explicit `--repo example/site --head feature/change --base release/next`. Use a direct command with `--body-file` for long text. The origin tracking ref for the head must already match HEAD. For T3, supply explicit head and base from the enrolled workspace or candidate. The T3 tool can push when called. Cross-environment and private requests are unsupported.

The hook uses `--delivery`. Ordinary `--verify` checks the content of an individual receipt. Delivery also checks local history under `~/.local/state/test-lab/history/`. Starting another clean attempt supersedes the earlier receipt immediately. Concurrent clean runs for the same state are refused. Dirty diagnostic runs cannot earn delivery proof or replace clean history.

A clean FAIL followed by a PASS on the same checkout, commit, target, runner and profile leaves delivery blocked. The later receipt records `prior_failure`. Inspect the failed run and fix the defect or the missing test precondition, such as resetting the isolated runtime before a first-visit check. Review and pin the corrected profile or test the corrected revision. Repeating a warm request cannot resolve a conflicting result. Keep the history alongside the evidence. This check only compares identical states and cannot connect failures across different profiles or machines.

The check is offline. It trusts local tracking refs, the reviewed profile and local evidence storage. A remote change after fetch can escape detection. Outside the workspace, commands without an explicit repository can escape detection. Aliases, indirect scripts, alternate publishing tools and hosts that omit the event can also escape detection. Replay the actual host event before relying on enforcement. A passing subprocess test establishes the hook decision only.

Standalone `gh pr create --help` and `gh pr create -h` work without proof. Adding a help flag to a longer command does not exempt it from the gate.

The gate fails closed. A mention of the subcommand passes only as quoted data in one simple `echo`, `printf` or `git commit` command, as in a commit message or a log line. Output to a file with `>` or `>>` is allowed. A command that mentions it and also contains `$`, a backtick, `#`, a brace, a newline, a pipe, a list, a subshell, input redirection or another program, or that cannot be parsed, is treated as a request. Multi-line or heredoc commit messages that mention it are therefore refused; put the message in a file and use `git commit -F`.

Run the offline integration tests with `python3 -B -m unittest discover -s test-lab/tests -p test_proof_gate.py -v`. These invoke the configured hook command under a temporary home in a disposable repository populated from the local checkout. No request is sent.

### Merging, and a required check on GitHub

An agent's merge in an enrolled workspace needs the same proof, for the exact commit GitHub would merge and its current target. This covers `gh pr merge` and the T3 merge tool; the raw API routes, `--admin` and `--auto` are refused. Give the number, `--repo OWNER/REPO` and `--match-head-commit <sha>` in one plain command, so GitHub refuses if the branch moves after the check. A merge command the gate cannot read is refused in any folder, because it may be for an enrolled repository. The gate stops mistakes, not someone hiding a command on purpose; only a required status on GitHub does that. A workspace that lists branches gates only those. A person merging on GitHub's website is not covered by a local hook.

To cover that too, post the proof to the commit and require it in a branch rule:

    python3 -I scripts/post_status.py --tree <checkout> --profile <profile> --base refs/remotes/origin/<target>

It posts `test-lab/proof` only for a passing, current proof. Requiring it affects everyone who merges to that branch, so agree on it with the team first.
