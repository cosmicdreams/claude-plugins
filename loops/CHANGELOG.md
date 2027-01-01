# Changelog

## 0.7.5

- `sense` reads Jira, read only: status, assignee and comment changes show on the ticket's unit, a done ticket leaves the rings, and a teammate's comment or a new assignment waits for you.

## 0.7.4

- `loops.py update` refreshes everything in the installed copy (scripts, dashboard, templates, workflows) and restarts the services that run it. `install-workflows` copies the same files without restarting anything.
- Setup no longer installs the launchd sensing agent, and removes one left by an older version. The `loops-sense` workflow is the only scheduler.

## 0.7.3

- An account whose limit has reset since T3 last read it counts as having allowance again, so pick-up no longer skips it.

## 0.7.2

- Errors in a DDEV site's web log: starting or restarting the site adds no findings, deprecations are ignored, and an exception logged several ways is one finding. A log line is read once. A finding leaves after seven days without a new occurrence, and a dismissed one stays away until the error has been quiet that long.

## 0.7.1

- A nightly failure that repeats stays one finding and keeps the date it started. Dismissing it lasts until other checks fail on that branch, and a passing run closes it.

## 0.7.0

- The issue and the pull request are two separate links on each item, for GitHub and Jira. Double-clicking an item, or pressing Enter on it, opens its issue; an item with none says "No issue".
- The browser's Back and Forward buttons move through the items and step lists you opened. Clicking a selected item no longer closes it; use the close button or the empty space in the rings.

## 0.6.0

- The desktop widget and its app are gone, and so is `loops.py watch`. A new app named Loops sends the notifications under its own name, and a click opens the item in the dashboard. The old app must be removed by hand; see `macwidget/README.md`.

## 0.5.0

- A prioritized ticket is picked up on its own and worked to an open pull request, one at a time, in projects that ask for it (`pickup` in `loops.json`).
- An open question raises a macOS notification, and again every two hours in the daytime. Each daily ticket question is a `loops-ticket` run of its own that stays open for 20 hours, and one nobody answered says so.
- `ticket_gate.py` refuses a ticket filed around Loops. `outer draft` prints one finding's ticket, so a yes in a conversation can file it at once.

## 0.4.0

- History is kept for 190 days. Source runs go to their own stream, last run only; `loops.py streams` lengthens an older history without touching anything else.
- A failed check, a merge conflict or an unanswered comment sends work back to Edit. `loops.py rework` prints what to fix, and the `loops-rework` workflow asks before it starts an agent.
- Findings become ticket drafts on one page; `loops-outer` asks about them once a day and files only approved ones, in the project's official tracker.
- A `signal.received` that carries its own `draft` goes straight to your yes or no, and the dashboard lists every draft waiting for one, with its age. A signal nobody drafted says so. Only the exact text you were shown is filed: if the draft changed while the question waited, it is asked again.
- A filed Jira ticket's key is read from the answer's data, not from the request `twg` repeats.
- Health findings expire after three days. One PHP error logged twice is one signal, and web server errors are recognised.
- New: a signal when the same kind of correction comes back in five threads in a week, and `loops.py week` with four numbers.
- The menu bar app no longer holds a processor core after its connection to the bus ends.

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
