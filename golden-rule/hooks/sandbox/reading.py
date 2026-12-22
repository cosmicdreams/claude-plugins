#!/usr/bin/env python3
"""Read a shell command well enough to say which programs it runs, with which words, in which folder.

The guard used to split the text on separators, so a commit message, a script written through a heredoc or
a variable's name could look like a command. This reader follows quotes, heredocs, subshells, command
substitutions, literal variables and `for` lists. It never runs anything. What it cannot follow it says so
(`unclear`), and the caller then judges every folder the command could be in.
"""
from __future__ import annotations

import itertools
import os
import re
from dataclasses import dataclass, field

LIMIT = 64  # combinations of variable values followed for one command
NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
ASSIGN = re.compile(r"([A-Za-z_][A-Za-z0-9_]*)=(.*)", re.S)
KEYWORDS = {"do", "then", "else", "elif", "if", "while", "until", "!", "{", "}", "time", "coproc"}
WRAPPERS = {"sudo", "env", "command", "builtin", "exec", "nohup", "nice", "noglob", "nocorrect", "caffeinate"}
SHELLS = {"sh", "bash", "zsh", "dash", "ksh"}
UNKNOWN = "\x00"  # stands for a value the reader does not know
MKTEMP = re.compile(r"\s*(/usr/bin/)?mktemp(\s+-[dqu]+|\s+-t\s+[\w.-]+)*\s*")
FRESH = "/private/tmp/golden-rule-mktemp"  # stands for the new path mktemp prints


@dataclass
class Call:
    """One program: its words (quotes removed, variables filled in), the folder it runs in, and whether it
    is fed by xargs. An unknown value inside a word is UNKNOWN."""
    words: list[str]
    where: str
    xargs: bool = False


@dataclass
class Reading:
    calls: list[Call] = field(default_factory=list)
    folders: set[str] = field(default_factory=set)
    unclear: bool = False


class Word:
    def __init__(self):
        self.values, self.started, self.quoted = [""], False, False

    def add(self, options: list[str]):
        self.started = True
        if len(self.values) * len(options) > LIMIT:
            options = [UNKNOWN]
        self.values = [value + option for value in self.values for option in options]


class Reader:
    def __init__(self, text: str, resolve, out: Reading, here: list[str], values: dict[str, list[str]], depth: int = 0):
        self.s, self.i, self.resolve, self.out = text, 0, resolve, out
        self.here, self.values, self.depth = here, values, depth
        self.scopes: list[tuple[list[str], dict[str, list[str]]]] = []
        self.heredocs: list[tuple[str, bool, bool, list[Word]]] = []
        self.piped = False
        self.pipeline = {"shell": False, "text": ""}  # does a stage read commands from its input; what was printed into it
        self.herestring = False
        self.clear()

    def clear(self):
        self.stage: list[Word] = []
        self.word = Word()
        self.target = False  # the next word is a redirection's target

    # ---- nested text ----

    def nested(self, text: str, here: list[str] | None = None):
        if self.depth > 8:
            self.out.unclear = True
            return
        Reader(text, self.resolve, self.out, list(here or self.here), dict(self.values), self.depth + 1).read()

    def closing(self, start: int, opener: str, closer: str) -> int:
        """The index of the closer that matches an opener just before `start`, quotes respected."""
        depth, i = 1, start
        while i < len(self.s):
            c = self.s[i]
            if c == "\\":
                i += 1
            elif c == "'" and opener == "(":
                i = self.s.find("'", i + 1)
                if i < 0:
                    break
            elif c == '"' and opener == "(":
                i += 1
                while i < len(self.s) and self.s[i] != '"':
                    i += 2 if self.s[i] == "\\" else 1
            elif c == opener:
                depth += 1
            elif c == closer:
                depth -= 1
                if not depth:
                    return i
            i += 1
        self.out.unclear = True
        return len(self.s)

    def dollar(self):
        """A `$` form at the cursor: add its value to the word and read any command inside it."""
        s, i = self.s, self.i
        if s.startswith("$((", i):
            end = self.closing(i + 2, "(", ")")
            self.i = end + 1
            return self.word.add([UNKNOWN])
        if s.startswith("$(", i):
            end = self.closing(i + 2, "(", ")")
            self.nested(s[i + 2:end])
            self.i = end + 1
            return self.word.add([FRESH if MKTEMP.fullmatch(s[i + 2:end]) else UNKNOWN])
        if s.startswith("${", i):
            end = self.closing(i + 2, "{", "}")
            inner = s[i + 2:end]
            for text in re.findall(r"\$\(([^)]*)\)", inner):
                self.nested(text)
            self.i = end + 1
            return self.word.add(self.values.get(inner, [UNKNOWN]) if NAME.fullmatch(inner) else [UNKNOWN])
        match = NAME.match(s, i + 1)
        if match:
            self.i = match.end()
            return self.word.add(self.values.get(match[0], [UNKNOWN]))
        if i + 1 < len(s) and s[i + 1] in "0123456789@*#?$!-":
            self.i = i + 2
            return self.word.add([UNKNOWN])
        self.i = i + 1
        self.word.add(["$"])

    def backtick(self):
        end = self.s.find("`", self.i + 1)
        if end < 0:
            self.out.unclear, end = True, len(self.s)
        self.nested(self.s[self.i + 1:end])
        self.word.add([UNKNOWN])
        self.i = end + 1

    def double(self):
        self.word.started = self.word.quoted = True
        self.i += 1
        while self.i < len(self.s) and self.s[self.i] != '"':
            c = self.s[self.i]
            if c == "\\" and self.i + 1 < len(self.s):
                nxt = self.s[self.i + 1]
                self.word.add(["" if nxt == "\n" else nxt if nxt in '$`"\\' else c + nxt])
                self.i += 2
            elif c == "$":
                self.dollar()
            elif c == "`":
                self.backtick()
            else:
                self.word.add([c])
                self.i += 1
        if self.i >= len(self.s):
            self.out.unclear = True
        self.i += 1

    def single(self, escapes: bool):
        self.word.started = self.word.quoted = True
        self.i += 1
        while self.i < len(self.s) and self.s[self.i] != "'":
            if escapes and self.s[self.i] == "\\":
                self.i += 1
            self.word.add([self.s[self.i:self.i + 1]])
            self.i += 1
        if self.i >= len(self.s):
            self.out.unclear = True
        self.i += 1

    # ---- words and programs ----

    def end_word(self):
        if self.word.started:
            if self.target:
                if self.herestring:
                    self.pipeline["text"] = self.word.values[0]
                self.target = self.herestring = False
            else:
                self.stage.append(self.word)
        self.word = Word()

    def heredoc(self):
        """At `<<`: note the delimiter; the body is taken at the end of the line."""
        self.i += 2
        dash = self.s.startswith("-", self.i)
        self.i += dash
        match = re.compile(r"[ \t]*((?:'[^'\n]*'|\"[^\"\n]*\"|\\.|[^\s;&|<>()'\"\\])+)").match(self.s, self.i)
        if not match:
            self.out.unclear = True
            return
        self.i = match.end()
        raw = match[1]
        self.heredocs.append((re.sub(r"['\"\\]", "", raw), raw != re.sub(r"['\"\\]", "", raw), bool(dash), self.pipeline))

    def bodies(self):
        """At the start of a line: take the bodies of the heredocs the line before opened."""
        for delimiter, literal, dash, pipeline in self.heredocs:
            body = []
            while self.i < len(self.s):
                end = self.s.find("\n", self.i)
                end = len(self.s) if end < 0 else end
                line = self.s[self.i:end]
                self.i = end + 1
                if (line.lstrip("\t") if dash else line) == delimiter:
                    break
                body.append(line)
            text = "\n".join(body)
            if pipeline["shell"]:
                self.nested(text)  # a shell reads the body as commands; to any other program it is data
            elif not literal:
                for inner in re.findall(r"\$\(([^()]*)\)|`([^`]*)`", text):
                    self.nested(inner[0] or inner[1])
        self.heredocs = []

    @staticmethod
    def reads_input(args: list[str]) -> bool:
        """Whether a shell with these arguments takes its commands from its input: no -c and no script."""
        i = 0
        while i < len(args):
            arg = args[i]
            if arg in ("-", "/dev/stdin", "/dev/fd/0"):
                return True
            if arg.startswith("--"):
                i += 2 if arg in ("--rcfile", "--init-file") else 1
            elif re.match(r"[-+][A-Za-z]", arg):
                if "c" in arg:
                    return False
                if "s" in arg:
                    return True
                i += 2 if arg[-1] in "oO" else 1
            else:
                return False  # a script file
        return True

    @staticmethod
    def program(words: list[str]) -> tuple[list[str], bool]:
        """The words from the program itself on: keywords, assignments and wrappers such as sudo left out."""
        xargs, i = False, 0
        while i < len(words):
            word = words[i]
            name = os.path.basename(word)
            if word in KEYWORDS or ASSIGN.fullmatch(word):
                i += 1
            elif name in WRAPPERS or name == "xargs":
                xargs = xargs or name == "xargs"
                i += 1
                while i < len(words) and words[i].startswith("-"):
                    i += 2 if words[i] in ("-n", "-P", "-I", "-L", "-u", "-s", "-d") else 1
            elif name == "timeout" and i + 1 < len(words):
                i += 1
                while i < len(words) and words[i].startswith("-"):
                    i += 2 if words[i] in ("-s", "-k") else 1
                i += 1  # the duration
            else:
                break
        return words[i:], xargs

    def end_stage(self, pipe: bool = False):
        self.end_word()
        self.stage_done(pipe)
        if not pipe:
            self.pipeline = {"shell": False, "text": ""}

    def stage_done(self, pipe: bool):
        stage, piped = self.stage, self.piped or pipe
        self.piped = pipe
        self.stage, self.target = [], False
        if not stage:
            return
        first = [word.values[0] for word in stage]
        if first[0] == "for" and len(first) > 2 and first[2] == "in":
            self.values[first[1]] = [value for word in stage[3:] for value in word.values][:LIMIT] or [UNKNOWN]
            return
        if first[0] in ("for", "select"):
            self.values.pop(first[1], None) if len(first) > 1 else None
            return
        if first[0] == "case":
            self.out.unclear = True
        body = stage[1:] if first[0] in ("export", "local", "typeset", "declare", "readonly") else stage
        if body and all(ASSIGN.fullmatch(word.values[0]) for word in body):
            for word in body:
                name = ASSIGN.fullmatch(word.values[0])[1]
                self.values[name] = [value.split("=", 1)[1] for value in word.values]
            return
        combinations = 1
        for word in stage:
            combinations *= len(word.values)
        if combinations > LIMIT:
            self.out.unclear = True
            lists = [first]
        else:
            lists = [list(words) for words in itertools.product(*(word.values for word in stage))]
        moved: list[str] = []
        for words in lists:
            words, xargs = self.program(words)
            if not words:
                continue
            name = os.path.basename(words[0])
            if name in ("cd", "chdir"):
                args = [word for word in words[1:] if not re.fullmatch(r"-[LPqs]+|--", word)]
                if args[:1] == ["-"] or any(UNKNOWN in arg for arg in args) or piped:
                    self.out.unclear = True  # a pipeline's cd may or may not last
                for here in self.here:
                    folder = self.resolve(args[0] if args else "~", here)
                    self.out.folders.add(folder)
                    moved.append(folder)
                    if UNKNOWN in folder:
                        moved.append(here)  # read on from where it was too, so a later relative cd is not lost
                continue
            if name in ("pushd", "popd", "source", "."):
                self.out.unclear = True
            if name == "eval":
                self.nested(" ".join(words[1:]))
                self.out.unclear = True
            if name in ("echo", "printf", "print"):
                # As echo joins its words, and as printf '%s\n' puts each on a line.
                said = [word for word in words[1:] if not re.fullmatch(r"-[neErR]+", word)]
                self.pipeline["text"] += "\n" + " ".join(said).replace("\\n", "\n") + "\n" + "\n".join(said)
            if name in SHELLS and self.reads_input(words[1:]):
                self.pipeline["shell"] = True
                self.nested(self.pipeline["text"])
            if name in SHELLS:
                for at, word in enumerate(words[1:-1], 1):
                    if re.fullmatch(r"-[a-z]*c[a-z]*", word):
                        self.nested(words[at + 1])
                        break
            for here in self.here:
                self.out.calls.append(Call(words, here, xargs))
        if moved and not piped:
            self.here[:] = sorted(set(moved))[:LIMIT]

    # ---- the text ----

    def read(self):
        s = self.s
        while self.i < len(s):
            c = s[self.i]
            test = (bool(self.stage) and self.stage[0].values[0] == "[[" and self.word.values[0] != "]]"
                    and self.stage[-1].values[0] != "]]")
            if c == "\\":
                if s[self.i + 1:self.i + 2] != "\n":
                    self.word.add([s[self.i + 1:self.i + 2]])
                self.i += 2
            elif c == "'":
                self.single(False)
            elif s.startswith("$'", self.i):
                self.i += 1
                self.single(True)
            elif c == '"':
                self.double()
            elif c == "$":
                self.dollar()
            elif c == "`":
                self.backtick()
            elif c == "#" and not self.word.started:
                end = s.find("\n", self.i)
                self.i = len(s) if end < 0 else end
            elif c in " \t\r":
                self.end_word()
                self.i += 1
            elif test and c in "()<>&|":
                self.end_word()
                self.i += 1
            elif c == "\n":
                self.end_stage()
                self.i += 1
                self.bodies()
            elif s.startswith("<<<", self.i):
                self.end_word()
                self.target = self.herestring = True
                self.i += 3
            elif s.startswith("<<", self.i):
                self.end_word()
                self.heredoc()
            elif s.startswith(("<(", ">("), self.i):
                end = self.closing(self.i + 2, "(", ")")
                self.nested(s[self.i + 2:end])
                self.word.add([UNKNOWN])
                self.i = end + 1
            elif c in "<>" or s.startswith("&>", self.i):
                if self.word.started and not self.word.quoted and self.word.values[0].isdigit():
                    self.word = Word()  # the descriptor in `2>`
                self.end_word()
                self.i += len(re.compile(r"&?>>?[&|!]?|<[>&]?").match(s, self.i)[0])
                self.target = True
            elif c == ";":
                self.end_stage()
                self.i += 1
            elif c == "&":
                self.end_stage()
                self.i += 2 if s.startswith("&&", self.i) else 1
            elif c == "|":
                both = s.startswith("||", self.i)
                self.end_stage(pipe=not both)
                self.i += 2 if both or s.startswith("|&", self.i) else 1
            elif c == "(":
                self.open()
            elif c == ")":
                self.end_stage()
                if self.scopes:
                    here, self.values = self.scopes.pop()
                    self.here = here
                self.i += 1
            else:
                self.word.add([c])
                self.i += 1
        self.end_stage()
        if self.scopes or self.heredocs:
            self.out.unclear = True

    def open(self):
        s = self.s
        if self.word.started:
            end = self.closing(self.i + 1, "(", ")")
            if s[self.i + 1:end].strip() == "" and not self.word.values[0].endswith("="):
                self.out.unclear = True  # a function: its body runs wherever it is called
                self.clear()
            else:
                self.word.add([UNKNOWN])  # an array or a glob qualifier
                for text in re.findall(r"\$\(([^()]*)\)", s[self.i + 1:end]):
                    self.nested(text)
            self.i = end + 1
        elif s.startswith("((", self.i) and not self.stage:
            self.i = self.closing(self.i + 1, "(", ")") + 1
        else:
            if self.stage and any(word.values[0] not in KEYWORDS for word in self.stage):
                self.out.unclear = True
            self.stage = []
            self.scopes.append((list(self.here), dict(self.values)))
            self.here = list(self.here)
            self.piped = False
            self.i += 1


def read(text: str, cwd: str, resolve) -> Reading:
    """Every program a command runs. `resolve(path, folder)` makes a path absolute."""
    out = Reading(folders={cwd})
    Reader(text, resolve, out, [cwd], {}).read()
    return out
