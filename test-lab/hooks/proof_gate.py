"""Opt-in PreToolUse check. Never runs a profile command or a publishing tool."""
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import signal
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
                                   stderr=subprocess.DEVNULL, timeout=10).strip()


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


OPTIONS = r"(?:\s+-\S+(?:\s+[^\s-]\S*)?)*"  # gh takes options between pr and the subcommand
PHRASE = re.compile(r"\bgh\b.*?\bpr" + OPTIONS + r"\s+(?:create|new)\b", re.S)  # new is gh's own alias
MERGE = re.compile(r"\bgh\b.*?\bpr" + OPTIONS + r"\s+merge\b", re.S)
API_MERGE = re.compile(r"\bgh\b.*?\bapi\b.*?(?:/pulls/[^\s/]+/merge\b|"
                       r"\b(?:mergePullRequest|enablePullRequestAutoMerge|enqueuePullRequest)\b)", re.S)
# Each step gets longer than it needs, because a busy machine is slow; the whole decision still ends in time.
SECONDS = 25  # for the whole decision, under the hook's 30: a hook that times out lets the request through


def mentions_only(words):
    """True for a simple command that prints or records text and never runs it."""
    if not words or words[0] in ("echo", "printf"):
        return True
    return words[0] == "git" and words[1:2] == ["commit"]


def is_request(cmd, phrase=PHRASE, verb="(?:create|new)"):
    """Fail closed. A mention passes only as quoted data in one echo, printf or git commit."""
    if not phrase.search(cmd) and not phrase.search(re.sub(r"\$(?=['\"])|[\"'\\]", "", cmd)):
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
        if Path(word).name == "gh" and re.search(r"(?:^|\s)pr" + OPTIONS + r"\s+" + verb + r"(?:\s|$)",
                                                 " ".join(w for w in words[i+1:] if not re.search(r"\s", w))):
            return True  # A gh word followed by the subcommand is a request wherever it appears.
    # One simple command only: no pipes, lists, subshells or input. Output to a file is data.
    if any(set(w) <= set(";&|()<>") and w not in (">", ">>") for w in words):
        return True
    # If no single word holds the phrase, it spans words (an alias or other indirection).
    return not (mentions_only(words) and any(phrase.search(w) for w in words))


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


def allowed_target(project, entry, base):
    """A re-targeted branch may go only where the workspace's reviewed profile may be used."""
    bases = (project.get("default") or {}).get("bases")
    return not bases or base in bases or base == entry["base"]


def is_merge_request(event):
    """True when the tool call would merge a pull request."""
    tool = event["tool_name"]
    if tool == "Bash":
        cmd = event["tool_input"]["command"].replace("\\\n", "")
        if re.fullmatch(r"gh[ \t]+pr[ \t]+merge[ \t]+(?:--help|-h)", cmd.strip()):
            return False
        return is_request(cmd, MERGE, "merge") or is_request(cmd, API_MERGE, "merge")
    return tool == "pull_request_merge" or tool.endswith("__pull_request_merge")


def plain_repository(name):
    """OWNER/REPO in lower case, from the forms gh accepts for github.com; empty for anything else."""
    name = re.sub(r"^(?:https?://|ssh://git@|git@)?(?:www\.)?github\.com[/:]", "", str(name).casefold())
    name = name.removesuffix("/").removesuffix(".git")
    return name if re.fullmatch(r"[\w.-]+/[\w.-]+", name) else ""


def merge_target(cmd):
    """(number, repository, expected head) of one literal gh pr merge command."""
    words = shlex.split(cmd)
    require(len(words) >= 3 and Path(words[0]).name == "gh" and words[1:3] == ["pr", "merge"]
            and not any(c in cmd for c in "\n`$;&|<>"),
            "run gh pr merge directly, as one command, with the pull request number and --repo")
    # Outside quotes only plain words, so the shell runs exactly the words read here.
    plain = re.sub(r"'[^']*'|\"[^\"\\]*\"", "q", cmd)
    require("\\" not in cmd and re.fullmatch(r"(?:[\w./:=@,+ \t-]|(?<=[\w(])#)+", plain),
            "quote or remove the shell characters in this merge command")
    named = [w.partition("=")[0] for w in words]
    require(sum(w == "--repo" or w.startswith("-R") for w in named) == 1 and named.count("--match-head-commit") < 2,
            "name --repo once, and --match-head-commit once")
    selector, repo, expected, auto, args = "", "", "", False, iter(words[3:])
    for word in args:
        key, sep, value = word.partition("=")
        if key in ("--repo", "-R"):
            repo = value if sep else next(args, "")
        elif key in ("--body", "-b", "--body-file", "-F", "--subject", "-t", "--author-email", "-A"):
            if not sep:
                next(args, "")
        elif key == "--match-head-commit":
            expected = value if sep else next(args, "")
        elif not word.startswith("-"):
            require(not selector, "name one pull request")
            selector = word
        else:
            require(key in ("--merge", "-m", "--squash", "-s", "--rebase", "-r", "--delete-branch", "-d", "--auto"),
                    "unsupported gh pr merge option " + key)
            auto = auto or key == "--auto"
    # A pull request address would override --repo, and a branch name can move, so only a number will do.
    require(selector.isdecimal() and plain_repository(repo), "name the pull request by number, and --repo OWNER/REPO")
    return selector, plain_repository(repo), expected, auto


def pull_request(selector, repo):
    """The branch, target and head commit GitHub would merge."""
    raw = subprocess.run(["gh", "pr", "view", str(selector), "--repo", repo,
                          "--json", "headRefName,baseRefName,headRefOid"],
                         capture_output=True, text=True, timeout=10, stdin=subprocess.DEVNULL)
    require(raw.returncode == 0, "GitHub did not say what this pull request would merge; try again")
    facts = json.loads(raw.stdout)
    return facts["headRefName"], facts["baseRefName"], facts["headRefOid"]


def check_merge(event, policy, seen):
    """Merging needs the proof that opening needed, for the commit GitHub would merge."""
    shell, data = event["tool_name"] == "Bash", event["tool_input"]
    cmd = data["command"].replace("\\\n", "") if shell else ""
    cwd = Path(event["cwd"]).resolve(strict=True)
    projects = json.loads(policy.read_text())
    require(isinstance(projects, dict), "expected a workspace map")
    inside = [Path(p) for p in projects if cwd.is_relative_to(Path(p))]
    workspace = max(inside, key=lambda p: len(p.parts)) if inside else None
    # Read the request before deciding that it is none of this gate's business: a merge it cannot read is refused
    # wherever it runs, because it may be for an enrolled repository.
    if shell:
        selector, repo, expected, auto = merge_target(cmd)
    else:
        repo, expected, auto = data.get("repository") or "", data.get("expectedHeadSha"), data.get("auto")
        # A name that is not OWNER/REPO can be another host's; refuse it here, or where it mentions an enrolled one.
        require(not repo or plain_repository(repo) or not workspace and not any(
            entry["repo"].casefold() in str(repo).casefold() for entry in projects.values()),
            "name the repository as OWNER/REPO")
        repo = plain_repository(repo) if repo else projects[str(workspace)]["repo"].casefold() if workspace else ""
    if workspace is None or projects[str(workspace)]["repo"].casefold() != repo:
        # The repository named decides, not the folder the command runs in.
        workspace = next((Path(p) for p, entry in projects.items() if entry["repo"].casefold() == repo), None)
    if workspace is None:
        return
    project = projects[str(workspace)]
    if shell:
        require(os.environ.get("GH_HOST", "github.com") == "github.com", "merge on github.com")
    else:
        require(not data.get("environmentId") and not data.get("stack"),
                "merge one pull request at a time, from this machine")
        selector = data.get("number") or git(cwd, "branch", "--show-current")
    head, base, sha = pull_request(selector, project["repo"])
    entry = project["branches"].get(head)
    if entry is None and "default" not in project:
        return  # this workspace proves only the branches it lists
    seen.update(request=True, workspace=workspace, head=head, base=base, merge=True)
    if entry is None:
        entry = default_entry(project["default"], workspace, head, base)
    require(allowed_target(project, entry, base), "no reviewed profile for this branch and target")
    tree = Path(entry["tree"]).resolve(strict=True)
    require(tree.is_relative_to(workspace) and tree != workspace, "unexpected candidate checkout")
    seen.update(sha=git(tree, "rev-parse", "HEAD"), observed_at=now())
    require(seen["sha"] == sha, "the pull request's commit is not the one in " + tree.name +
            ": update that checkout, prove it, then merge")
    # GitHub must refuse if the branch moves between this check and the merge.
    require(not auto, "an automatic merge could take a later commit than the proven one: merge when checks pass")
    require(expected == sha, "say which commit was proven: " +
            ("--match-head-commit " if shell else "expectedHeadSha ") + sha)
    # A stacked branch is re-targeted as the ones below it merge; its proof must be for the current target.
    proven(entry, tree, base)


def proven(entry, tree, base):
    """Refuse unless the entry's receipt is current, clean and for this target."""
    profile = Path(entry["profile"])
    receipt = Path(entry.get("receipt") or "latest")
    require(profile.is_absolute() and (receipt.is_absolute() or str(receipt) == "latest"),
            "use absolute evidence paths")
    require(hashlib.sha256(profile.read_bytes()).hexdigest() == entry["sha256"],
            "profile changed since review")
    result = subprocess.run([sys.executable, "-I", RUNNER, "--tree", tree, "--profile", profile,
                             "--base", "refs/remotes/origin/" + base, "--verify", receipt, "--delivery"],
                            capture_output=True, timeout=15)
    if result.returncode:
        diagnostic = result.stderr.decode(errors="replace").strip()
        if diagnostic.startswith(("UNVERIFIED | conflicting clean", "UNVERIFIED | a newer attempt")):
            raise ValueError(diagnostic[:300])
        raise ValueError("no passing proof of this commit. Run verify_change.py in " + Path(tree).name +
                         ", then ask again")


def is_pr_request(event):
    """True when the tool call would open or merge a pull request, so the gate must decide."""
    if is_merge_request(event):
        return True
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
    if is_merge_request(event):
        return check_merge(event, policy, seen)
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
    proven(entry, tree, base)


def report(seen, allowed, reason=""):
    """Tell the loops bus what the gate decided, when the request belongs to an enrolled workspace."""
    if not seen.get("request") or not seen.get("workspace"):
        return
    if seen.get("merge") and allowed:
        return  # the merge itself is what happens next; it is reported when GitHub records it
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


class OutOfTime(Exception):
    """Not an OSError, so no step that tolerates a failed command can swallow the deadline."""


def out_of_time(*_):
    raise OutOfTime("the proof check ran out of time; try again")


def main():
    sys.path.insert(0, str(Path(__file__).resolve().parent))  # -I drops the script's folder
    if sys.argv[1:] == ["--serve"]:
        return serve()
    seen = {}
    try:
        if hasattr(signal, "setitimer"):  # not on Windows
            signal.signal(signal.SIGALRM, out_of_time)
            signal.setitimer(signal.ITIMER_REAL, SECONDS)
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
