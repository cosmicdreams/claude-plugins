# loops

An event bus for the inner and outer loops. It does not define or run steps: other plugins publish events to it and listen on it.

- `loops:setup` installs a local NATS server with JetStream (macOS for now), an 8-day event stream and a state bucket.
- `loops:status` shows where every unit of work sits, after importing what already exists: worktrees, test-lab receipts and GitHub pull requests.
- test-lab's quick checks and pull request gate report `quick.checked`, `pr.allowed` and `pr.refused`. With `"gate": {"mode": "bus", "decider": [...]}` in loops.json, the gate runs as a service on `loops.gate.<project>.pr.requested` and a pull request is refused when nothing answers.
- `loops.py sense` (every five minutes under launchd) turns outer-loop signals into `signal.received`: Slack messages matching a pattern, read with `agent-slack`; error lines from running DDEV sites in enrolled workspaces; unhealthy loop health reports.
- `widget/index.html` is the Loops desktop app: install it from the Claude desktop app. It runs `~/.local/share/loops/scripts/loops.py status --json`, redraws on each event from `loops.py watch`, and keeps its settings (projects to watch, their names, the Jira link) in `~/.config/loops/widget.json`. Right-click for settings.

Events use CloudEvents field names in plain JSON. The steps of each loop live in `~/.config/loops/loops.json`; adding a step is one entry. See `references/design.md`.

Event data holds client ticket titles and stays on the machine. Nothing from the bus belongs in this repository.
