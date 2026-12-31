# loops

An event bus for the inner and outer loops. It does not define or run steps: other plugins publish events to it and listen on it.

- `loops:setup` installs a local NATS server with JetStream (macOS for now), an 8-day event stream and a state bucket.
- `loops:status` shows where every unit of work sits, after importing what already exists: worktrees, test-lab receipts and GitHub pull requests.
- test-lab's quick checks and pull request gate report `quick.checked`, `pr.allowed` and `pr.refused`. With `"gate": {"mode": "bus", "decider": [...]}` in loops.json, the gate runs as a service on `loops.gate.<project>.pr.requested` and a pull request is refused when nothing answers.
- `loops.py install-workflows` copies `workflows/*.ts` into T3 Code's workflow folder (`~/.t3/workflows`), where T3 runs them on schedule with code steps only. `loops-import` imports every five minutes, so the rings stay current without a launchd agent. `setup` runs it too.
- Evidence counts only for the commit a branch is on. Quick checks, live proofs and gate decisions carry `sha` and `observed_at` and move a branch's head; the importers publish `head.observed` when a worktree (or, for branches with no worktree, GitHub) shows a different commit. Evidence for another commit goes into history only. Holds are kept per reason (quick check, proof, gate, review) and each clears only on its own passing event. A `ticket.created` or `unit.linked` event may name its `tracker` (for example `Beads`); without one the dashboard says "ticket".
- `loops.py sense` (every five minutes under launchd) turns outer-loop signals into `signal.received`: Slack messages matching a pattern, read with `agent-slack`; error lines from running DDEV sites in enrolled workspaces; unhealthy loop health reports.
- `loops.py dashboard` (a launchd agent from setup) serves a read-only dashboard at `http://127.0.0.1:4280`: the two rings with every unit, hover labels, details and history on click, dots that glide when work moves, Recent (one line per unit), the outer-loop detectors, and display settings. It only shows; it takes no process actions. Plain HTML, CSS and JavaScript modules in `dashboard/`, no libraries. `loops.py dashboard --url` prints the address with its token; the Loops app's "Open dashboard" and a click on the widget open it.
- `macwidget/` is the macOS desktop widget and its app. The widget is display-only; see its README.

Events use CloudEvents field names in plain JSON. The steps of each loop live in `~/.config/loops/loops.json`; adding a step is one entry. See `references/design.md`.

Event data holds client ticket titles and stays on the machine. Nothing from the bus belongs in this repository. The dashboard listens on 127.0.0.1 only, needs the token in `~/.config/loops/dashboard-token` (an HttpOnly cookie after the first visit), refuses other host names and cross-site posts, and loads no remote code.
