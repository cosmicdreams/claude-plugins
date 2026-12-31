# Rule-to-enforcer table

Each workflow rule paired with what enforces it. `workshop:harden` maintains this table and `scripts/rule_table.py check` validates it.

- **Level** is one of `architecture`, `hook`, `schema`, `lint`, `test`, `prose`.
- **Enforcer** names the check (path or plugin). Required unless the level is `prose`.
- **Runs in** is `ci`, `local` or `both`: where the enforcer runs. `local` means a contributor's machine (a Claude Code hook, a git hook, a command someone has to remember). Required unless the level is `prose`.
- **Proven on** names the real past mistake the enforcer was seen to fail on. Required unless the level is `prose`.
- **Repeats** counts times a rule was broken after it was written down. A `prose` row with 2 or more repeats is a hardening candidate.

| Rule | Source | Level | Enforcer | Runs in | Proven on | Repeats |
| --- | --- | --- | --- | --- | --- | --- |
| A main worktree keeps no committable change | global instructions, golden rule | hook | `golden-rule` plugin (PreToolUse and PostToolUse guard) | local | fired in a live session on 2026-11-06, refusing a delegate call that named a main worktree path; its own suite covers edits and commits | 0 |
| Spell out acronyms on first use, except the blessed list | memory note `feedback_acronym_rule.md` | prose | | | | 13 |
| Every stage of a multi-agent workflow restates the owner's permission limits | memory note `feedback_restate_limits_every_stage.md` | prose | | | | 1 |
| Synthesis outputs become tracked cards immediately | memory note `feedback_synthesis_to_backlog.md` | prose | | | | 1 |
| Reverting a fix locally still exercises its committed paths | 2026-12-11 regression replay | architecture | `test-lab/scripts/verify_change.py` combines committed and local paths | local | The original two-file revert selected zero checks. The repaired runner caught the escaped markup on the same revert. | 0 |
| Check visible first-visit errors even when the server logs are clean | 2026-12-11 mobile pilot | test | `test-lab/scripts/drupal_page.cjs` in the cold browser check | local | A deprecation appeared above a valid heading on both revisions. After the fix the check passed twice, including after a package reinstall. | 0 |
| Collect runtime logs after a failed browser assertion | 2026-12-11 mobile pilot | test | `observe_after` in `test-lab/scripts/verify_change.py` | local | A missing image stopped the initial run before log collection. The replay recorded the browser failure and the log result. | 0 |
| Delivery requires the latest matching clean proof with no conflicting failure | 2026-12-11 proof review | test | `verify_change.py --verify DIR --delivery` and `test-lab/tests/test_proof_gate.py` | local | The old receipt was accepted after a failed check in a disposable checkout. The regression test now rejects the old receipt and two warm retries. | 0 |
| Check proof before pull request creation in both hosts | 2026-12-11 inner loop plan | prose | | | | 0 |
| The proof gate refuses only real pull request creation, not mentions of it | 2026-12-12 live pilot | test | `is_request` in `test-lab/hooks/proof_gate.py` and `test_mention_in_quoted_text_is_not_a_request` | local | The installed hook refused a commit message and a log line that only named the subcommand. The new test failed on those three mentions before the fix and passes after, while 25 wrapped, substituted, piped, chained, multi-line or comment-hidden requests stay refused. Four automated security reviews found bypasses in the earlier fixes (substitution, variable indirection, piping allowlisted output into a shell, newline-separated commands, a mid-word # the parser read as a comment); each was reproduced as a failing test before the fix. | 0 |
| Merge only what a current proof covers | 2026-12-26 loop review | hook | `check_merge` in `test-lab/hooks/proof_gate.py` and `test_merging_needs_the_same_proof` | local | Two client pull requests merged on 2026-12-18 with no passing proof on record. The test refuses a merge with a missing receipt or another commit, and allows the proven one. A merge on GitHub's website is covered only where a branch rule requires the `test-lab/proof` status. | 0 |
| A branch is not held for a failure its base also has | 2026-12-26 loop review | test | `judge` in `test-lab/scripts/verify_change.py` and the `Compare` tests | local | Ten client proofs in a row ended FAIL or UNVERIFIED, some for configuration drift already on the base. The tests excuse only an identical failure and refuse skipped, missing or edited evidence. | 0 |
