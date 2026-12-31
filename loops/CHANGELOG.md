# Changelog

## 0.3.0

- Dashboard: `loops.py dashboard` serves a read-only view at 127.0.0.1:4280, live over Server-Sent Events, started at login by setup. Token cookie, host and origin checks, strict Content Security Policy.
- Jira keys are also read from pull request descriptions. Projects carry `jira`, so "No Jira issue" is shown only for projects that use Jira.
- `status` adds `latest` (one line per unit), per-unit `history`, `proof`, `gate`, and `detectors`. Merged work leaves the rings three days after it merges. The same happening arriving under two names counts once.
- Widget: display-only; a click opens the dashboard. Display settings moved to the dashboard; the app reads them on every refresh. No white project color.

## 0.2.0

- Phase 2: test-lab quick checks and the pull request gate report to the bus. Publishes pass `--no-templates`, because the nats tool expands `{{...}}` in message bodies.
- Phase 3: the gate can run as a service on the bus (`serve-gate`, a launchd agent) and fails closed when nothing answers.
- Phase 5: `sense` publishes outer-loop signals from Slack, DDEV logs and loop health, every five minutes.
- Phase 6: the macOS desktop widget (`macwidget/`), with `status --json` carrying steps, recent events and projects, and `watch` for live redraws.
- setup installs a stable copy in `~/.local/share/loops` and points its agents there.

## 0.1.0

- First release: phase 1 of the loops plan. `loops:setup` installs a loopback NATS server with an 8-day event stream and a state bucket on macOS. `loops:status` imports worktrees, test-lab receipts and GitHub pull requests read-only and prints where every unit sits on the inner and outer loops.
