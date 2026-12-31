# loops design

Plan of record: `plans/2026-12-19-loops-event-bus.md` in the outer workspace.

- **Bus:** a NATS server with JetStream on each machine. Phase 1 listens on 127.0.0.1 with a generated password.
- **Events:** CloudEvents field names in plain JSON, published to `loops.evt.<project>.<type>` with `Nats-Msg-Id` set to the event `id`, so a repeat within 24 hours is stored once. The reducer also ignores repeated ids. `source.ran` goes to `loops.run.<source>` in its own stream, last run only: every five minutes from every source, it was 9 of every 10 events and buried the history.
- **Unit:** the event `subject`, which is the Jira key when the branch or title carries one of the project's Jira prefixes, otherwise `<project>:<branch>`.
- **Steps:** `~/.config/loops/loops.json`. Each step lists the event types that move a unit into it. A type no step claims is reported as unplaced.
- **State:** the latest event per unit decides its step; `held` comes from that event. `unit.closed` removes a unit.
- **Importers (phase 1, read only):** worktrees with a commit in the window, test-lab receipts (health runs excluded), GitHub pull requests updated in the window.
- **Not yet:** gate requests on the bus, the Windows node, outer-loop adapters, the widget helper.
