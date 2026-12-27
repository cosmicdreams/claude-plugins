---
name: triage
description: >
  Open the local triage screen to start, keep, park or kill Next-Adventures ideas one at a time.
  Trigger phrases: "triage the funnel", "triage ideas". Not for pipeline health; use ideas-funnel:supervise.
---

# Triage adventures

The person decides; this skill only opens the screen and, when asked, prepares suggestions.

Run in the background, with the configured virtual-environment Python and the live vault folder:

```bash
<python> <plugin>/scripts/triage.py --vault <vault>
```

It listens on 127.0.0.1 only and opens a browser. Give the user the printed URL. Stop it when they finish. If the port is taken, the screen is probably already open: check `http://127.0.0.1:4719/` before passing another `--port`.

- **Start** opens a T3 thread in the vault project that does the note's first step, read-only, and sets `status: running`. If T3 refuses, the note does not change.
- **Keep** leaves the status and records `triaged_at`, which also delays auto-parking by 30 days.
- **Park** sets `status: parked` and `revisit_when`. **Kill** sets `status: killed` and `killed_reason`.
- **Undo** restores the exact previous note, unless something else edited it since. A started thread cannot be undone.

Every decision is appended to `_meta/ideas-funnel-decisions.jsonl` with the suggestion shown at the time. Read it as data when tuning scoring or feeds.

## Suggestions

When asked for suggestions, read the open notes and write `_meta/ideas-funnel-suggestions.json`: `{"<file>.md": {"decision": "start|keep|park|kill", "reason": "<one sentence>"}}`. Say what each was judged from. Never apply suggestions yourself, and never call the server's decision endpoint for the user.

Edited notes are ordinary vault changes. Commit only the notes decided in this session, and only when asked.
