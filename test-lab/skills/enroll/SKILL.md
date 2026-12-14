---
name: enroll
description: >
  Opt a project into the inner loop's proof gate with one command: find the project's
  checks, write one profile for every branch, have the person approve it once, enroll the
  workspace and prove the current branch. Also opts a project out, or lists enrolled
  projects. Not for writing tests (test-lab:automate).
---

# Opt a project in or out

After enrolling, a pull request from any branch in the workspace needs a passing receipt
for exactly that checkout, commit and target. The receipt is written by `verify_change.py`;
the gate is `hooks/proof_gate.py`. Read `${CLAUDE_PLUGIN_ROOT}/references/verify-change.md`
for the receipt rules before Step 2.

Arguments: `enroll` (default), `unenroll` or `status`. `status` and `unenroll` need no steps
below: run `python3 -I ${CLAUDE_PLUGIN_ROOT}/scripts/enroll.py status` or
`... unenroll --workspace <outer workspace>`, show the output, stop.

## Step 1: find the workspace and what it already checks

- The outer workspace holds the worktrees. The reference checkout is usually
  `<workspace>/worktrees/main`. Confirm it from Git, not from the folder name.
- The origin must be a GitHub repository.
- List the checks the project already has: CI workflow files, `composer.json` and
  `package.json` scripts, `phpunit.xml*`, `phpcs.xml*`, `phpstan.neon*`,
  `playwright.config.*`, `.ddev/` commands. Use what the project already runs. Invent none.
- Drupal: every PHP, Composer and Drush command runs through `ddev exec` or a DDEV command.
  `scripts/drupal_profile.py` builds a Drupal profile from shared checks.

## Step 2: write one profile for every branch

Write it outside the workspace, at `~/.config/test-lab/profiles/<project>.json`.

- Every file a branch might change must match the `paths` of at least one test check
  (`junit`, `playwright` or `assert`). A change outside them leaves the receipt PARTIAL
  and the gate refuses it.
- `junit` and `playwright` checks pin the exact expected test names in `cases`.
  When a test is added or removed the profile changes, and the person approves it again.
- Keep the default path cheap. Put slow, flaky or diagnostic checks on narrow `paths`.
- Give each check a `hint`: the next command to run when it fails.

## Step 3: ask once

Show the profile in plain language: which checks, which files each covers, roughly how
long the whole run takes, and anything it cannot check. Ask the person to approve it.
Enrollment pins this exact file; editing it later disables proof until it is enrolled again.

## Step 4: enroll

```sh
python3 -I ${CLAUDE_PLUGIN_ROOT}/scripts/enroll.py enroll --workspace <outer workspace> \
  --profile ~/.config/test-lab/profiles/<project>.json [--bases main,release/next] [--codex]
```

Pass `--bases` when the project only targets certain branches. Pass `--codex` when the
person uses Codex here: Codex reads hooks from the workspace, and must be trusted in
`/hooks`. Claude loads the gate from this plugin and needs nothing more.

## Step 5: prove the current branch

From the branch's checkout:

```sh
python3 -I ${CLAUDE_PLUGIN_ROOT}/scripts/verify_change.py --profile <profile> \
  --base refs/remotes/origin/<target>
```

Report PASS, FAIL, PARTIAL or UNVERIFIED with the run folder and the time it took. A FAIL
here is a finding about the project or the profile, not a reason to loosen the profile.

## Rules

- Never weaken a check to get a first PASS. Report it and ask.
- Never enroll a workspace that overlaps another enrolled one.
- Client details, tickets and evidence stay in the private profile and receipts, never in a
  public repository.
