# loops

An event bus for the inner and outer loops. It does not define or run steps: other plugins publish events to it and listen on it.

- `loops:setup` installs a local NATS server with JetStream (macOS for now), an 8-day event stream and a state bucket.
- `loops:status` shows where every unit of work sits, after importing what already exists: worktrees, test-lab receipts and GitHub pull requests.

Events use CloudEvents field names in plain JSON. The steps of each loop live in `~/.config/loops/loops.json`; adding a step is one entry. See `references/design.md`.

Event data holds client ticket titles and stays on the machine. Nothing from the bus belongs in this repository.
