# Changelog

## 0.3.3

**Harmless commands are no longer refused.** The guard split a command's text on `;`, `&&` and `|`, so text could pass for a command. `hooks/sandbox/reading.py` now reads quotes, heredocs, subshells, `$(...)`, simple variables and `for` lists. Of the 21 refusals recorded between 2026-11-09 and 2026-12-22, nearly all were false alarms of these kinds:

- `git -C main worktree remove <feature>` was read as removing main. Only the worktree the command names counts now.
- `rm` of a scratch folder was refused when the command also named main. Only what `rm`, `rmdir`, `mv` or `trash` is given counts now.
- Commits, rebases and cherry-picks in a feature worktree were refused after a pipe, in a subshell, or with brackets in the message.
- Git commands written into a heredoc, a commit message or an `echo` were read as commands.
- Every command naming a main folder whose repository no longer exists was refused.
- Main folders in the system's temporary folders (test fixtures) are no longer governed for commands, unless a policy container covers them.
- A file moved into main is no longer deleted by the check afterwards, because it may be the only copy. It is left there and reported, however it was moved.

It also sees more: a commit or push inside `bash -c`, `eval`, `$(...)` or a function, and a main worktree reached through a variable or a loop, is now refused.

## 0.3.2

- A fast-forward of main to what the hosted remote's main already holds (`git pull --ff-only`) is accepted silently, checked live with `git ls-remote origin` against an origin URL the command did not change. Any other move of main's HEAD or branch is now undone (back to the branch and commit from before the command), not only reported: a feature branch fast-forwarded through `FETCH_HEAD`, another remote, a forged `refs/remotes/origin/main` or a rewritten origin URL. Pulls and merges of other branches into main are also refused up front.
- On the work account the plugin is loaded from `worktrees/main/golden-rule`: commands may name that folder (read it, pull it), and a pull that updates its tracked files is not reported. Every guard path stays protected: tracked files by the main-worktree revert, and any untracked or ignored file appearing under the plugin is reported.
- The guard's Python runs with `-B -X pycache_prefix=/var/empty/golden-rule`, so it never reads or writes bytecode beside itself: a planted `__pycache__` cannot run inside the guard.
- Changes found by automated security reviews of this fix.

## 0.3.1

- Shell redirections (`2>&1`, `> log`) are no longer read as path arguments. `git worktree remove ../feature 2>&1` run from main was refused as a removal of main, because `2>&1` resolved to a path inside it.
- Another plugin's argument vector is quoted before it is judged, so an argument such as `>` or one with a space is read as the single word it is, not as a redirection or two words (found by an automated security review of the fix above).

## 0.3.0

**The rule is narrowed to its purpose: a main worktree keeps no committable change.** 0.2.0 sandboxed every command and quarantined main worktrees, which blocked running main as a dev instance and broke tools that apply their own sandbox (Codex).

- No sandbox, no tripwire, no quarantine. Around a command run in or naming a main worktree, `git status` is taken before and after; tracked files the command changed are restored from HEAD and new unignored files are deleted, with a report. Files already changed before are left alone and reported.
- Gitignored files in main change freely, whatever their size or depth, judged as `git status` judges them (global excludes included). `vendor/`, `node_modules/` and the files folder are no longer denied to commands.
- Git commands that would move main's HEAD or branch are refused before they run; `pull --ff-only`, `fetch`, `worktree add`, restoring files and `reset --hard` to HEAD are allowed.
- Dot folders and everything else outside a main worktree are no longer guarded: `~/.gitconfig`, `~/.git-hooks`, `~/.codex`, `~/.claude/AGENTS.md` and skills `hooks/` folders are dropped from the policy. Self-protection covers only the plugin's files, the settings hook and settings that would switch it off.
- `EnterWorktree` into main is allowed, and MCP calls are no longer refused just because the session works inside main.
- `hooks/sandbox/ignored.py` is replaced by `hooks/sandbox/committable.py`.

## 0.2.0

- **Gitignored, untracked files in a main worktree may be written.** They are not part of the reference, so DDEV, Composer and a database import can run in main to compare it with a feature branch. Tracked files (ignored or not), untracked files git does not ignore, `!` re-included paths, the ignore files that decide it and the git metadata stay protected.
- One source, `hooks/sandbox/ignored.py`; git decides and no ignore pattern is translated. Edit, Write and MCP ask `git check-ignore`; the sandbox allows the ignored files and folders that exist, as git lists them (a folder only when it is ignored itself); the tripwire accepts a changed ignored file only by a rule that was there, unchanged, before the command, and compares tracked modifications, deletions and unignored files with git's listings.
- Refused whatever git says: case- and normalisation-variant spellings of tracked paths, submodule contents, ignore files, `.git`, hard-linked files. Git runs as `/usr/bin/git` from a clean environment. The settings hook gets the same checks (a patch the person applies).
- The allowance applies to main worktrees a command runs in or names; others stay denied whole. After such a command, git's list of modified and deleted tracked files is compared with the one from before, and a difference quarantines the worktree. It costs under a second for such a command.
- The rule the model reads says which files are the exception.
- Tests: 3 more mocked hook tests, 17 more end-to-end sandbox tests, and a fixture test of the three layers' decisions, including an expert review's bypasses.

## 0.1.1

- Other plugins' PreToolUse hooks run after the guard wraps a Bash or Monitor command, so they now read the command as written. The wrapper carries it verbatim as the body of a quoted heredoc that the outer shell never expands, instead of as base64. Before, every command-inspecting hook saw only an encoded blob, and a hook that checks words as paths refused long commands.
- The bootstrap reads the command from that heredoc (`run.py --stdin`) and gives it no input, as the Bash tool gives none. `--command <base64>` still works for a mod loaded before this version.

## 0.1.0

**First release: the golden rule as a mod.** Main is never the operating surface, enforced in process on every tool call rather than asked for in an instruction file that may not load.

- The rule reaches the model in the system prompt, or, on a Team seat where the built-in guard keeps mods out of it, on each prompt and each subagent's prompt.
- Edit, Write, NotebookEdit and EnterWorktree into a main worktree are refused, with the worktree command to use instead.
- Bash and Monitor commands run inside a macOS sandbox that denies writes to main worktrees, their git state and the folders that hold them, while feature-worktree work (fetch, `worktree add --no-track`, commit, push, branch deletion) still works. Profiles for the fifty-odd main worktrees in the project folders compile in milliseconds through chunked regex rules.
- From a governed repository, pushes to `main`, `gh pr merge --admin` and API writes to `refs/heads/main` are refused; ungoverned repositories are left alone.
- MCP tools that would write to a main worktree, and other plugins' file writes and processes, are covered.
- The guard protects itself and puts back a setting a command used to switch it off.
- A tripwire quarantines a main worktree when a container or another outside process changes it during a command; `/golden-rule clear` lifts it, from the person only.
- Edits are judged case-insensitively and by the file they would leave; a linked main worktree's metadata outside its folder is protected; the folders holding protected files cannot be moved; failures refuse or quarantine instead of passing.
- Paths are resolved component by component (symlinks before `..`), file-identity paths are refused, git metadata is found from each main worktree's actual layout (separate git dirs, any linked-worktree id), and pushes are judged per command segment in the directory they run in.
- A link that leads nowhere is refused; MCP calls are refused while the session works inside a main worktree; a separate git dir's `.git` pointer is protected; settings are recognised by their resolved file; pushes follow every `git -C` and treat directory changes they cannot follow conservatively.
- MCP string arguments within the system's path limits are placed with links followed (newlines included), longer content is never mistaken for a path; settings files are resolved at each write.
- Tests: 33 mocked hook tests, 56 end-to-end sandbox tests on fixture repositories (normal, linked, separate-git-dir and long-path main worktrees), and a live headless run on the personal and Team accounts.
