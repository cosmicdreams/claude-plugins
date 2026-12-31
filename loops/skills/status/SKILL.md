---
name: status
description: >
  Show where every unit of work sits on the inner and outer loops, read from the loops event bus.
  Imports what already exists first (worktrees, test-lab receipts, GitHub pull requests) when asked
  to refresh. Read-only outside the bus. Not for installing the bus (loops:setup).
---

# Where the work is

```bash
python3 -I "${CLAUDE_PLUGIN_ROOT}/scripts/loops.py" import --days 14
python3 -I "${CLAUDE_PLUGIN_ROOT}/scripts/loops.py" status
```

Skip `import` when the user only wants the current view. Add `--project <name>` to either for one project, `--json` to `status` for machine output, and `--write-kv` to update the key-value bucket.

Report the ring as printed: each step with its units, held units and why, then any unplaced event types (events no step claims yet). Do not guess positions the output does not show. Event data holds client ticket titles: keep it in this conversation, never in a public repository or post.
