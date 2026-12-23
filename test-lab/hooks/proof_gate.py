"""Opt-in PreToolUse check. Never runs a profile command or a publishing tool."""
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import subprocess
import sys

POLICY = Path.home() / ".config/test-lab/projects.json"
RUNNER = Path(__file__).resolve().parents[1] / "scripts/verify_change.py"


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def now():
    return dt.datetime.now(dt.timezone.utc).isoformat().replace("+00:00", "Z")


def git(tree, *args):
    return subprocess.check_output(["git", "-C", tree, *args], text=True,
                                   stderr=subprocess.DEVNULL, timeout=3).strip()


def shell_request(command):
    # Accept one literal command. Values such as a title cannot supply flags.
    words = shlex.split(command)
    require(len(words) >= 3 and Path(words[0]).name == "gh" and words[1:3] == ["pr", "create"]
            and not any(c in command for c in "\n`$;&|<>"),
            "run gh pr create directly in the verified checkout, with a body file")
    options = {}
    args = iter(words[3:])
    for word in args:
        if word in ("--draft", "--fill"):
            continue
        key, sep, value = word.partition("=")
        key = {"-R": "--repo", "-B": "--base", "-H": "--head", "-t": "--title",
               "-F": "--body-file", "-b": "--body"}.get(key, key)
        require(key in ("--repo", "--base", "--head", "--title", "--body-file", "--body")
                and key not in options, "unsupported or repeated gh option")
        if not sep:
            value = next(args, "")
        require(value and not value.startswith("-"), "missing gh option value")
        options[key] = value
    return {k[2:]: v for k, v in options.items()}


def explicit_repositories(command):
    """Recognize repository selectors before rejecting out-of-workspace creation."""
    words = shlex.split(command)
    for i, word in enumerate(words):
        if word in ("-R", "--repo"):
            value = words[i+1] if i+1 < len(words) else ""
        elif word.startswith("--repo="):
            value = word[7:]
        elif word.startswith("-R"):
            value = word[2:].removeprefix("=")
        else:
            continue
        yield value.casefold().removeprefix("github.com/")


PHRASE = re.compile(r"\bgh\b.*?\bpr\s+create\b", re.S)


def mentions_only(words):
    """True for a simple command that prints or records text and never runs it."""
    if not words or words[0] in ("echo", "printf"):
        return True
    return words[0] == "git" and words[1:2] == ["commit"]


def is_request(cmd):
    """Fail closed. A mention passes only as quoted data in one echo, printf or git commit."""
    if not PHRASE.search(cmd):
        return False
    if any(c in cmd for c in "$`\n\r#{}"):
        # Substitution or indirection could run or hide the request. A newline starts another
        # command, and the lexer reads # and braces differently from the shell.
        return True
    lexer = shlex.shlex(cmd, posix=True, punctuation_chars=True)
    lexer.whitespace_split = True
    lexer.commenters = ""
    try:
        words = list(lexer)
    except ValueError:
        return True  # Unparseable.
    for i, word in enumerate(words):
        if Path(word).name == "gh" and ["pr", "create"] in (words[j:j+2] for j in range(i+1, len(words))):
            return True  # A gh word followed by pr create is a request wherever it appears.
    # One simple command only: no pipes, lists, subshells or input. Output to a file is data.
    if any(set(w) <= set(";&|()<>") and w not in (">", ">>") for w in words):
        return True
    # If no single word holds the phrase, it spans words (an alias or other indirection).
    return not (mentions_only(words) and any(PHRASE.search(w) for w in words))


def default_entry(default, workspace, head, base):
    """Build a branch entry from a project-level enrollment: the checkout of head, latest receipt."""
    require(isinstance(default, dict) and set(default) <= {"reference", "profile", "sha256", "bases"},
            "invalid project default")
    require(base in default.get("bases", [base]), "no reviewed profile for this branch and target")
    reference = Path(default["reference"]).resolve(strict=True)
    require(reference.is_relative_to(workspace), "unexpected reference checkout")
    trees, tree = [], None
    for line in git(reference, "worktree", "list", "--porcelain").splitlines() + [""]:
        if line.startswith("worktree "):
            tree = line[9:]
        elif line == "branch refs/heads/" + head:
            trees.append(tree)
    require(len(trees) == 1, "no single checkout of this branch in the workspace")
    return dict(tree=trees[0], base=base, profile=default["profile"], sha256=default["sha256"],
                receipt="latest")


def is_pr_request(event):
    """True when the tool call would open a pull request, so the gate must decide."""
    tool = event["tool_name"]
    if tool == "Bash":
        cmd = event["tool_input"]["command"].replace("\\\n", "")
        return is_request(cmd) and not re.fullmatch(r"gh[ \t]+pr[ \t]+create[ \t]+(?:--help|-h)", cmd.strip())
    return tool == "pull_request_create" or tool.endswith("__pull_request_create")


def check(event, policy, seen=None):
    """Raise ValueError to refuse. `seen` collects what is known about a pull request request for reporting."""
    seen = {} if seen is None else seen
    if not is_pr_request(event):
        return
    seen["request"] = True
    shell = event["tool_name"] == "Bash"
    data = event["tool_input"]
    cmd = data["command"].replace("\\\n", "") if shell else None
    cwd = Path(event["cwd"]).resolve(strict=True)
    projects = json.loads(policy.read_text())
    require(isinstance(projects, dict), "expected a workspace map")
    matches = [Path(path) for path in projects if cwd.is_relative_to(Path(path))]
    if not matches:
        if shell:
            enrolled = {entry["repo"].casefold() for entry in projects.values()}
            require(enrolled.isdisjoint(explicit_repositories(cmd)),
                    "run gh pr create from the enrolled repository's verified checkout")
        return
    workspace = max(matches, key=lambda p: len(p.parts))
    seen["workspace"] = workspace
    project = projects[str(workspace)]
    request = shell_request(cmd) if shell else data
    head, base = request.get("head"), request.get("base")
    seen.update(head=head, base=base)
    require(head and base and head != base, "supply explicit, distinct head and base branches")
    entry = project["branches"].get(head)
    if entry is None and "default" in project:
        entry = default_entry(project["default"], workspace, head, base)
    require(entry and entry["base"] == base, "no reviewed profile for this branch and target")
    tree = Path(entry["tree"]).resolve(strict=True)
    try:  # the commit this decision is about, and when it was read (Loops Rule 2.1)
        seen.update(sha=git(tree, "rev-parse", "HEAD"), observed_at=now())
    except (OSError, subprocess.SubprocessError):
        pass
    require(tree.is_relative_to(workspace) and tree != workspace and
            Path(git(tree, "rev-parse", "--show-toplevel")).resolve() == tree,
            "unexpected candidate checkout")
    require(cwd.is_relative_to(tree) or (not shell and cwd == workspace),
            "run in the verified checkout")
    repo = project["repo"]
    require(re.fullmatch(r"[\w.-]+/[\w.-]+", repo), "invalid project repository")
    origin = git(tree, "remote", "get-url", "origin").removesuffix(".git")
    require(origin in ("https://github.com/" + repo, "git@github.com:" + repo),
            "origin differs from enrolled repository")
    require(git(tree, "branch", "--show-current") == head, "wrong checkout branch")
    if shell:
        require(request.get("repo") == repo and os.environ.get("GH_HOST", "github.com") == "github.com",
                "specify the enrolled GitHub repository with --repo")
        try:
            pushed = git(tree, "rev-parse", "--verify", "refs/remotes/origin/" + head)
        except subprocess.CalledProcessError:
            pushed = None  # git's own error text means nothing to the reader
        require(pushed, head + " is not on GitHub yet: push it, then ask again")
        require(pushed == git(tree, "rev-parse", "HEAD"),
                "GitHub's " + head + " differs from this checkout: push the latest commit, then ask again")
    else:
        require(not request.get("environmentId") and not request.get("private"),
                "cross-environment or private delivery needs separate verification")
    profile = Path(entry["profile"])
    receipt = Path(entry["receipt"])
    require(profile.is_absolute() and (receipt.is_absolute() or entry["receipt"] == "latest"),
            "use absolute evidence paths")
    require(hashlib.sha256(profile.read_bytes()).hexdigest() == entry["sha256"],
            "profile changed since review")
    result = subprocess.run([sys.executable, "-I", RUNNER, "--tree", tree, "--profile", profile,
                             "--base", "refs/remotes/origin/" + base, "--verify", receipt, "--delivery"],
                            capture_output=True, timeout=6)
    if result.returncode:
        diagnostic = result.stderr.decode(errors="replace").strip()
        if diagnostic.startswith(("UNVERIFIED | conflicting clean", "UNVERIFIED | a newer attempt")):
            raise ValueError(diagnostic[:300])
        raise ValueError("missing, stale or unsuccessful proof. Check verify_change.py --verify with --delivery")


def report(seen, allowed, reason=""):
    """Tell the loops bus what the gate decided, when the request belongs to an enrolled workspace."""
    if not seen.get("request") or not seen.get("workspace"):
        return
    try:
        from loops_emit import emit
    except ImportError:
        return
    emit("pr.allowed" if allowed else "pr.refused", seen["workspace"], seen.get("head"),
         dict({"base": seen.get("base") or "", "held": not allowed, "detail": str(reason)[:200]},
              **({"sha": seen["sha"], "observed_at": seen["observed_at"], "live": True} if seen.get("sha") else {})),
         "mac/test-lab-gate")


ERRORS = (OSError, ValueError, KeyError, TypeError, AttributeError, subprocess.SubprocessError)


def decide(event, seen):
    """The local decision: None to allow, otherwise the reason it is refused."""
    try:
        if os.path.lexists(POLICY):
            check(event, POLICY, seen)
        return None
    except ERRORS as exc:
        return str(exc) or type(exc).__name__


def ask_bus(event):
    """Bus mode: ordinary commands pass here; a pull request asks the gate service and fails closed."""
    if not is_pr_request(event):
        return None
    from loops_emit import gate_request
    project = "none"
    try:
        cwd = Path(event["cwd"]).resolve()
        workspaces = [Path(p) for p in json.loads(POLICY.read_text()) if cwd.is_relative_to(Path(p))]
        project = max(workspaces, key=lambda p: len(p.parts)).name if workspaces else "none"
    except ERRORS:
        pass
    reply = gate_request(project, {"event": event, "env": {"GH_HOST": os.environ.get("GH_HOST")}})
    if not isinstance(reply, dict):
        return "the loops gate service did not answer, so the pull request is refused. Start it (loops.py setup) or set the gate mode to local"
    return None if reply.get("allow") is True else (reply.get("reason") or "refused by the loops gate service")


def serve():
    """Gate service mode, run by `nats reply` once per request: the body is in NATS_REQUEST_BODY."""
    seen = {}
    try:
        request = json.loads(os.environ["NATS_REQUEST_BODY"])
        event = request["event"]
        host = (request.get("env") or {}).get("GH_HOST")
        if host is None:
            os.environ.pop("GH_HOST", None)
        else:
            os.environ["GH_HOST"] = str(host)
        reason = decide(event, seen)
    except ERRORS + (TypeError,) as exc:
        reason = "unreadable gate request: " + str(exc)
    report(seen, reason is None, reason or "")
    print(json.dumps({"allow": reason is None, "reason": reason or ""}))
    return 0


def main():
    sys.path.insert(0, str(Path(__file__).resolve().parent))  # -I drops the script's folder
    if sys.argv[1:] == ["--serve"]:
        return serve()
    seen = {}
    try:
        event = json.load(sys.stdin)
        try:
            from loops_emit import gate_mode
            mode = gate_mode()
        except ImportError:
            mode = "local"  # without the bus helper the gate still decides here
        if mode == "bus":
            reason = ask_bus(event)
        else:
            reason = decide(event, seen)
            report(seen, reason is None, reason or "")
    except Exception as exc:  # noqa: BLE001 - any surprise refuses; exit 1 would let the request through
        reason = str(exc) or type(exc).__name__
    if reason is None:
        return 0
    print("Blocked (test-lab proof):", reason, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
