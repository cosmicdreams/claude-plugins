---
name: setup
description: >
  Install or repair the local loops event bus on this Mac: the NATS server as a login service, its
  six-month event history, the state bucket and the private steps config. Safe to rerun. Not for seeing
  where work is (loops:status).
---

# Set up the loops bus

macOS only for now. Needs `brew install nats-server nats` first.

```bash
python3 -I "${CLAUDE_PLUGIN_ROOT}/scripts/loops.py" setup
```

It writes, all private to the user:

- `~/.config/loops/creds.json` and `nats.conf`: a generated password; the server listens on 127.0.0.1 only.
- `~/.config/loops/loops.json`: the steps of each loop, copied from the plugin's template once. Edit it to add a step.
- `~/Library/LaunchAgents/com.cosmicdreams.loops.nats.plist`: starts NATS at login.
- Stream `LOOPS_EVENTS` (190 days or 1 GB, oldest dropped; an older, shorter one is lengthened), stream `LOOPS_RUNS` (the last run of each source) and bucket `loops-state`.

Setup also refreshes the installed Loops files and T3 Code workflows, restarts the dashboard, and removes the legacy launchd sensing agent. The `loops-sense` workflow schedules sensing. To refresh an existing install (it copies the files and restarts the services, nothing else), run the same command with `update` in place of `setup`.

Report the setup result from the last line it prints. On `{"error": ...}`, say what failed and stop.
