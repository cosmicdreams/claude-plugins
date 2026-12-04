---
name: slack
description: >
  Read-only Slack access: read Slack links, channels and threads, search, find channels.
  Uses the host's Slack connector for its workspace and the agent-slack CLI for any other
  workspace. Returns raw data and never sends or posts. Not for a ranked view of what
  matters (workshop:prioritize).
---

# lib:slack — Read Slack

## When to use

Full routing detail, kept out of the always-loaded skill listing:

> Read Slack: read a pasted Slack link, read channels, fetch messages, search, and find channels. Returns raw data only; no summarization or prioritization. Use when the user asks to READ or FETCH from Slack: "what's in #channel", "what's happening in #engineering", "search slack for X", "list my slack channels", "show messages from #general", "check slack", "fetch slack messages", "catch up on slack", "any updates in #X", "show me slack", or any message containing a `https://<workspace>.slack.com/` link. Also use when workshop:prioritize needs raw Slack data. Do NOT use for: sending, posting, or writing to Slack (this skill is read-only); summarized priority views or "what should I work on" (use workshop:prioritize).

Read-only: this skill does NOT send, post, react, or modify Slack in any way, even though the connector and agent-slack can. No summarization, no prioritization: return what Slack returned for the calling skill to process.

## Choose the route

There are two ways in. Pick by workspace, before the first call:

- **Host Slack connector.** Tools `slack_search_channels`, `slack_read_channel`, `slack_read_thread`, `slack_search_public_and_private` and `slack_search_users`. Tool names carry a host prefix and may be deferred; find them with tool search first. The connector acts as the account signed in to the host and reaches that account's one workspace.
- **`agent-slack` CLI.** Reaches every workspace the user has signed it in to (`agent-slack auth whoami` lists them). Check it is installed with `command -v agent-slack`.

Routing:

1. A link (`https://<workspace>.slack.com/...`) or a named workspace that is not the connector's workspace: use agent-slack. Do not try the connector first. If the request names a workspace and you do not know the connector's workspace, use agent-slack.
2. No connector in the session: use agent-slack.
3. Otherwise use the connector. If it returns `channel_not_found`, or the channels it returns are not the ones the user means, the target is in another workspace: retry with agent-slack.

Only when agent-slack is not installed, or is not signed in to that workspace, tell the user the link cannot be read and why. Never ask the user to paste Slack content while a route that can reach the workspace is still untried.

Before reporting that someone is waiting on the user in Slack, or that a message went unanswered, read the live thread. Draft files and notes go stale.

### agent-slack read commands

Use only these read commands; never `message send`, `edit`, `delete`, `draft`, `compose` or `react`. Output is JSON.

| Need | Command |
|---|---|
| A pasted message link | `agent-slack message get "<url>" --resolve-users --max-body-chars -1` |
| A whole thread from a link | `agent-slack message list "<url>" --resolve-users --max-body-chars -1` |
| Recent channel or DM history | `agent-slack message list <channel-id> --workspace <workspace-url> --limit 50 --resolve-users` (take the ID from a link's `/archives/<channel-id>`; a bare channel URL is rejected) |
| Messages since a timestamp | add `--oldest <ts>` to the history command |
| Search | `agent-slack search messages "<query>" --workspace <workspace-url>` |
| A user | `agent-slack user get <user-id> --workspace <workspace-url>` |
| Find a channel | `agent-slack channel list --workspace <workspace-url>` |

If calls start failing with an auth error, tell the user to refresh it with `agent-slack auth import-desktop` or `agent-slack auth import-chrome`; do not import, change or remove credentials yourself.

## Load config

Read `~/.claude/office-slack.local.md` if it exists. Parse frontmatter fields:

- `channels` — list of channel names or IDs to watch (used as default when no channel is specified)
- `message_limit` — default number of messages to fetch per channel (default: `50`)

If the file does not exist, proceed without defaults — the caller must supply channel names explicitly.

## Connector operations

### Find a channel

`slack_search_channels` with the channel name as a keyword. Pass `channel_types: "public_channel,private_channel"` to include private channels. It returns the channel ID every other call needs. When invoked directly, present results as a Markdown table:

| Channel | ID | Topic |
|---|---|---|

### Read recent messages from a channel

`slack_read_channel` with `channel_id` and `limit` (1 to 100; default from config `message_limit`, else 50). Messages come newest first. To read a direct-message history, pass the other person's user ID as `channel_id`; find it with `slack_search_users`.

To read several channels, make the calls in parallel.

### Read since a timestamp

Pass `oldest` (a Slack timestamp, Unix seconds with a decimal such as `1709900000.123456`) to `slack_read_channel`. Follow `cursor` until the window is covered; if you stop early, report partial coverage.

### Read a thread

`slack_read_thread` with `channel_id` and the parent message's `message_ts`.

### Search messages

`slack_search_public_and_private` with subject words in `keywords` and people, channels and dates in `filters` (`in:<#C123>`, `from:<@U123>`, `after:YYYY-MM-DD`). It returns at most 20 results per page; follow `cursor` for more.

## Passing data to calling skills

Return what the connector or agent-slack returned. Do not summarize or interpret. The calling skill (e.g. `workshop:prioritize`) is responsible for all ranking, filtering, and presentation.

## Error handling

| Error | Action |
|---|---|
| No Slack connector in the session | Use agent-slack; if that is missing too, say both are unavailable and stop |
| `channel_not_found` from the connector | The channel is usually in another workspace: retry with agent-slack, passing a message link itself, or the channel ID with `--workspace` for its workspace. With a bare channel ID and several workspaces in `agent-slack auth whoami`, ask the user which workspace. If agent-slack cannot find it either, look the name up with `slack_search_channels` in case the ID is wrong |
| agent-slack not installed, or not signed in to the workspace | Say so, name the workspace, and stop |
| Rate limit | Wait 10 seconds and retry once; if it fails again, report the error |
| Any other error | Show it and stop — do not retry |
