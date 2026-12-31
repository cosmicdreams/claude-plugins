"""PreToolUse hook: in a project Loops picks work up from, a ticket is filed through Loops, never around it.

A ticket filed directly has no finding, no priority and no link to its fix. This reminds an agent that
forgot; it is not a security boundary, so a command it cannot read passes. Loops files its own
tickets from Python, not from an agent's shell, so this never sees them.
"""
import json
import os
from pathlib import Path
import re
import sys

LOOPS = Path(os.environ.get("LOOPS_CONFIG", Path.home() / ".config/loops")) / "loops.json"
PROJECTS = Path(os.environ.get("TESTLAB_PROJECTS", Path.home() / ".config/test-lab/projects.json"))
HEREDOC = re.compile(r"<<-?\s*(['\"]?)(\w+)\1([^\n]*)\n.*?^\s*\2\s*$", re.DOTALL | re.MULTILINE)
QUOTED = re.compile(r"'[^']*'|\"(?:\\.|[^\"\\])*\"", re.DOTALL)
CREATE = re.compile(r"(?:^|[;&|({\n]|\b(?:then|do|else|time|env|command)\b)\s*(?:\w+=\S*\s+)*(?:\S*/)?"
                    r"gh\s+issue\s+(?:create|new)\b([^;&|\n]*)")
SAY = """Blocked (Loops): tickets in this project go through Loops, so a finding, its priority and its fix stay joined.
1. Send the finding with its ticket written:
   python3 -I {loops} emit --type signal.received --project {project} --source mac/thread --subject review:<name> \
--data '{{"title": "...", "draft": {{"title": "...", "body": "...", "priority": "P2"}}}}'
2. Show the person the ticket: python3 -I {loops} outer draft review:<name>
3. After their yes: python3 -I {loops} outer create review:<name> --priority P2 --digest <digest from step 2>
Without a yes, stop after step 1: Loops asks them."""


def listed():
    """{slug: (workspace, repository)} of the projects Loops picks work up from."""
    names = set((json.loads(LOOPS.read_text()).get("pickup") or {}).get("projects") or {})
    out = {}
    for workspace, entry in json.loads(PROJECTS.read_text()).items():
        name = re.sub(r"[^a-z0-9-]+", "-", Path(workspace).name.lower()).strip("-")
        if name in names:
            out[name] = (Path(workspace).resolve(), str(entry.get("repo")).lower())
    return out


def filing(event):
    """The arguments of a direct filing, or None. Quoted text and heredoc bodies are words, not commands."""
    tool = event.get("tool_name") or ""
    if tool != "Bash":
        return "" if re.search(r"(?:^|__)create_issue$", tool) else None
    raw = str((event.get("tool_input") or {}).get("command") or "").replace("\\\n", " ")
    # A quoted repository is kept: it says which project the ticket is for.
    raw = re.sub(r"(--repo|-R)([ =]?)(['\"])([\w./:-]+)\3", r"\1\2\4", HEREDOC.sub(r"\3\n", raw))
    bare = QUOTED.sub("Q", raw)
    found = next((m for m in CREATE.finditer(bare) if not re.search(r"\s(?:--help|-h)\b", m.group(1))), None)
    return found.group(1) if found else None


def refusal(event):
    rest = filing(event)
    if rest is None:
        return ""
    projects = listed()
    named = re.search(r"\s(?:--repo|-R)[ =]?([\w./:-]+)", rest)
    if named and named.group(1) != "Q":
        repo = re.sub(r"^(?:https?://)?(?:www\.)?github\.com/", "", named.group(1).lower())
        name = next((n for n, (_, r) in projects.items() if r == repo), None)
    else:  # no repository named, or one hidden in a variable: the folder decides
        cwd = Path(event.get("cwd") or ".").resolve()
        name = next((n for n, (w, _) in projects.items() if cwd.is_relative_to(w)), None)
    return SAY.format(loops=Path(__file__).resolve().with_name("loops.py"), project=name) if name else ""


def main():
    try:
        said = refusal(json.load(sys.stdin))
    except (OSError, ValueError, AttributeError, TypeError):
        return 0
    if said:
        print(said, file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
