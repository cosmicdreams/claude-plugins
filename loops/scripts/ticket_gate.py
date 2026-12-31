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
CREATE = re.compile(r"(?:^|[;&|({\n]|\b(?:then|do|else|time|env|command|rtk|bypass)\b)\s*(?:\w+=\S*\s+)*(?:\S*/)?"
                    r"gh((?:\s+-\S+(?:\s+(?!issue\b)[^\s;&|-]\S*)?)*\s+)issue\s+(?:create|new)\b([^;&|\n]*)")
SAY = """Blocked (Loops): tickets in this project go through Loops, so a finding, its priority and its fix stay joined.
1. Send the finding with its ticket written:
   python3 -I {loops} emit --type signal.received --project {project} --source mac/thread --subject review:<name> \
--data '{{"title": "...", "draft": {{"title": "...", "body": "...", "priority": "P2"}}}}'
2. Show the person the ticket: python3 -I {loops} outer draft review:<name>
3. After their yes: python3 -I {loops} outer create review:<name> --priority P2 --digest <digest from step 2>
Without a yes, stop after step 1: Loops asks them."""


def listed():
    """{slug: (workspace, repository, T3 project)} of the projects Loops picks work up from."""
    names = (json.loads(LOOPS.read_text()).get("pickup") or {}).get("projects") or {}
    out = {}
    for workspace, entry in json.loads(PROJECTS.read_text()).items():
        name = re.sub(r"[^a-z0-9-]+", "-", Path(workspace).name.lower()).strip("-")
        if name in names:
            out[name] = (Path(workspace).resolve(), str(entry.get("repo")).lower(), names[name].get("t3_project"))
    return out


def commands(text):
    """The command text with quoted words as Q and comments gone. What `$(...)` and backticks run inside double quotes is
    put on its own line, because it runs."""
    out, ran, i = [], [], 0
    while i < len(text):
        c = text[i]
        if c == "\\":
            out.append(text[i:i + 2])
            i += 2
        elif c == "#" and (i == 0 or text[i - 1] in " \t\n;&|("):
            i = text.find("\n", i) if "\n" in text[i:] else len(text)
        elif c == "'":
            end = text.find("'", i + 1)
            out.append("Q")
            i = end + 1 if end >= 0 else len(text)
        elif c == '"':
            i += 1
            while i < len(text) and text[i] != '"':
                if text[i] == "\\":
                    i += 2
                elif text.startswith("$(", i) or text[i] == "`":
                    start = i + (2 if text[i] == "$" else 1)
                    i = closing(text, start) if text[i] == "$" else (text.find("`", start) + 1 or len(text) + 1) - 1
                    ran.append(commands(text[start:i]))
                    i += 1
                else:
                    i += 1
            out.append("Q")
            i += 1
        else:
            out.append(";" if c == "`" else c)
            i += 1
    return "\n".join(["".join(out), *ran])


def closing(text, i):
    """Where the `$(` opened just before `i` closes, past quotes and nested brackets."""
    depth = 1
    while i < len(text):
        c = text[i]
        if c == "\\":
            i += 1
        elif c == "'":
            i = text.find("'", i + 1) if "'" in text[i + 1:] else len(text)
        elif c == '"':
            i += 1
            while i < len(text) and text[i] != '"':
                if text.startswith("$(", i):
                    i = closing(text, i + 2)
                i += 2 if text[i:i + 1] == "\\" else 1
        elif c in "()":
            depth += 1 if c == "(" else -1
            if not depth:
                return i
        i += 1
    return len(text)


def filing(event):
    """The arguments of a direct filing, or None. Quoted text and heredoc bodies are words, not commands."""
    tool, given = event.get("tool_name") or "", event.get("tool_input") or {}
    if tool != "Bash":  # other trackers have a create_issue too; those are not this project's
        if not re.search(r"(?:github|t3-code).*__create_issue$", tool, re.IGNORECASE):
            return None
        repo = str(given.get("repository") or given.get("repo") or "")
        repo = "%s/%s" % (given["owner"], repo) if given.get("owner") and repo and "/" not in repo else repo
        return " --repo " + repo if "/" in repo else ""
    raw = str(given.get("command") or "").replace("\\\n", " ")
    # A quoted repository is kept: it says which project the ticket is for.
    raw = "\n".join(n.strip() for n in raw.splitlines() if n.strip())
    raw = re.sub(r"(--repo|-R)([ =]?)(['\"])([\w./:-]+)\3", r"\1\2\4", HEREDOC.sub(r"\3\n", raw))
    found = next((m for m in CREATE.finditer(commands(raw)) if not re.search(r"\s(?:--help|-h)\b", m.group(2))), None)
    return found.group(1) + found.group(2) if found else None


def refusal(event):
    rest = filing(event)
    if rest is None:
        return ""
    projects = listed()
    t3 = event["tool_name"] != "Bash" and (event.get("tool_input") or {}).get("projectId")
    named = re.search(r"\s(?:--repo|-R)[ =]?([\w./:-]+)", rest)
    if t3:
        name = next((n for n, p in projects.items() if p[2] == t3), None)
    elif named and named.group(1) != "Q":
        repo = re.sub(r"^(?:https?://)?(?:www\.)?github\.com/", "", named.group(1).lower())
        name = next((n for n, p in projects.items() if p[1] == repo), None)
    else:  # no repository named, or one hidden in a variable: the folder decides
        cwd = Path(event.get("cwd") or ".").resolve()
        name = next((n for n, p in projects.items() if cwd.is_relative_to(p[0])), None)
    return SAY.format(loops=Path(__file__).resolve().with_name("loops.py"), project=name) if name else ""


def main():
    try:
        said = refusal(json.load(sys.stdin))
    except (OSError, ValueError, AttributeError, TypeError, KeyError, RecursionError):
        return 0
    if said:
        print(said, file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
