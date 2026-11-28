# Step 1 — Setup: Mode, Config, State

## Detect mode

- If invoked with `--loop` (or via `/loop`), mode = **ambient**: delta-only, quiet output, and **skip the standing-obligations passes and the availability fetch** (steps 02/03 Pass 2 and step 04).
- Otherwise mode = **on-demand** (default): full picture across all passes.

## Load config

Check for config in order:
1. `.claude/workshop.json` in the current working directory
2. `~/.claude/workshop.json`

```bash
[ -f .claude/workshop.json ] && cat .claude/workshop.json || cat ~/.claude/workshop.json 2>/dev/null
```

If neither exists, run `workshop:config` to set up, then stop.

Parse `integrations.slack.workspaces` and `integrations.jira.servers`. **At least one** of the two must be configured. If BOTH are empty or missing, output:
```
No Slack workspaces or Jira servers configured in ~/.claude/workshop.json.
Run workshop:config to add at least one source.
```
Then stop. (A Slack-only or Jira-only setup is valid — the missing source is simply skipped.)

Use the selected config's `integrations.slack.workspaces[].channels` as the shared channel list; no private prioritize channel list. Missing channels are a coverage gap, not an all-clear.

Parse `data_path` for state file location (default: `~/.claude`).

## Load state

```bash
cat "${data_path}/workshop-prioritize.state.json" 2>/dev/null
```

Parse `last_run` ISO timestamp. If absent, default to 10pm of the previous calendar day:

```bash
python3 -c "
from datetime import datetime, timedelta
now = datetime.now()
prev_10pm = now.replace(hour=22, minute=0, second=0, microsecond=0) - timedelta(days=1)
print(prev_10pm.isoformat())
"
```

`last_run` defines the **overnight/delta window** (what's new since you last checked). Standing obligations (step 02/03 Pass 2) are independent of this window — they surface regardless of recency.

## Resolve the Slack workspace and user ID

Slack is read through the host's Slack connector (see `${CLAUDE_PLUGIN_ROOT}/references/connectors.md`), which is signed in to one workspace.

- Find which configured workspace that is by looking up one configured channel name from each workspace with `slack_search_channels` (include `private_channel` in `channel_types`). The workspace whose channel is found is the connected one. Every other configured workspace is a coverage gap: name it in `errors` and report `coverage.slack` as `partial`.
- Use the `user_id` already set on that workspace object. If it is missing, take the signed-in user's ID that the connector's search tool states in its description, or find the user by name with `slack_search_users`, and write the ID back to the config file. If neither gives one, set `user_id` to null (mention counts will be 0).

## Load Jira config

Each server in `integrations.jira.servers` has: `name`, `url`, `projects`, optional `config_file`. If `jira.servers` is empty or missing, Jira is skipped in step 3.

## Compute timestamps

```bash
# Slack oldest (Unix float)
python3 -c "from datetime import datetime; print(datetime.fromisoformat('{last_run}').timestamp())"
# Jira JQL date (YYYY-MM-DD)
python3 -c "from datetime import datetime; print(datetime.fromisoformat('{last_run}').strftime('%Y-%m-%d'))"
```

## Integration preflight

Slack has no command to probe. It is available when the session has the Slack connector's `slack_read_channel` and `slack_search_public_and_private` tools; load them through tool search if they are deferred. Set `slack_ok` accordingly.

Jira uses the circuit-breaker script, which caches its result for 5 minutes:

```bash
SCRIPT="${CLAUDE_PLUGIN_ROOT}/scripts/check-integration.sh"
jira_ok=true
if [[ $(jq '.integrations.jira.servers | length' ~/.claude/workshop.json 2>/dev/null) -gt 0 ]]; then
  "$SCRIPT" jira 2>&1 || jira_ok=false
fi
```

- If Slack workspaces are configured and there is no Slack connector — skip `steps/02-fetch-slack.md`; note "Slack unavailable: no Slack connector in this session" in the header. Do not fall back to a command-line tool.
- If `jira_ok=false` — skip `steps/03-fetch-jira.md`; note "Jira unavailable" in the header.
- If **both** are unavailable — output "All integrations unavailable — prioritize cannot run." and stop.

## Add Jira projects bound in T3

In T3 Code, a project can be bound to a Jira project, and those bindings change more often than the config file. Add the bound Jira projects to the configured ones. Skip this section when `jira_ok=false` or `jira.servers` is empty or missing.

The bindings are kept in `${data_path}/workshop-t3-jira-bindings.json` as `{"checked_at": "<ISO timestamp>", "projects": {"<Jira hostname>": ["KEY", ...]}}`. Use the file as it is, without calling T3, in ambient mode, outside T3 (no `t3_project_list` and `list_issues` tools after a tool search), and in on-demand mode when `checked_at` is set and less than 24 hours old and the user did not ask to refresh. Merge it as in items 4 and 5 of the list below, using the key where the error names a project title. When `checked_at` is null, also make `coverage.jira` `partial`. Treat an unreadable file as missing. If the file is missing in ambient mode inside T3, add `T3 Jira bindings not yet discovered; run prioritize on demand` to `errors` and make `coverage.jira` `partial`. Otherwise discover the bindings:

1. List every T3 project with `t3_project_list` and `limit: 100`, following `nextCursor` until it is null, and dedupe by `id`. The output is large; if the host saves it to a file, read the whole file with `jq` rather than the preview. Skip projects whose `archivedAt` or `deletedAt` is set. A failed page goes in `errors` as `T3 project list: <message>`.
2. Call `list_issues` with `projectId` set to each project's `id`, `state: "all"` and `limit: 1`, in parallel batches of at most 10. An error saying the project has no issue tracker means it is not bound; skip it. Any other failed call, or a non-empty `errors` array in a response, goes in `errors` as `T3 project <title>: <message>`.
3. A returned issue with `tracker: "jira"` gives the bound project key in `scope`. Take the site from the hostname of its `url` (`velir.atlassian.net`), not from its `host` field, which is only `atlassian.net`. A project with no issues returns none; skip it.
4. Find the server whose `url` has the same hostname and add each key to its `projects` if it is not already there. Change the list for this run only; never write the config file, and never remove a configured project.
5. If no configured server has that hostname, do not invent one, because its authentication settings are unknown. Add `T3 project <title> is bound to Jira <KEY> on <hostname>, which has no server in workshop.json` to `errors` and make `coverage.jira` `partial`.
6. If the project list failed, or a project failed in item 2 whose `repositoryIdentity` is not a GitHub or GitLab repository (those are bound to their git host, not Jira), make `coverage.jira` `partial` and also merge the keys from the existing bindings file, so a project found before is not lost.
7. Only after a clean discovery (item 6 did not apply), write every key found in item 3, grouped by hostname, to the bindings file with the current time. When item 6 applied, write the old and new keys together with `checked_at` set to null, so the next on-demand run tries again.

Proceed to `steps/02-fetch-slack.md` with: mode, the connected workspace and its channels, oldest_ts, user_id, jira servers list (with the T3 bindings added), last_run_date, errors, coverage.jira, which later steps may lower but never raise back to connected (skipping any source marked unavailable).
