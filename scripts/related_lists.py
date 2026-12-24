#!/usr/bin/env python3
"""Works out each source file's related files from the repo itself and writes the lists.

Part of the code-context-comments skill (../SKILL.md, section 1). For a repo where most files
already have a header, this adds the RELATED FILES list to each one from facts it can check:
imports, importers, tests, the scripts and workflows that run a file, web calls paired with the
API route that serves them, and the docs that refer to it. It never guesses a relationship.

    python3 related_lists.py show PATH..     # print the list a file would get, change nothing
    python3 related_lists.py apply [PATH..]  # write the lists (default: every source file)
    python3 related_lists.py missing         # files with no header to attach a list to
    python3 related_lists.py header SPEC     # SPEC is JSON {path: summary}: writes a new header
                                             # (that summary, then the list) on header-less files

`apply` only adds comment text. A file that already has a RELATED FILES list is left alone, and
a file with no header is skipped and named by `missing` (its header needs writing first).

RELATED FILES
- scripts/check_comments.py: run its `changed` after `apply` to prove only comments changed,
  and its `related` to confirm every path written here exists.
"""

from __future__ import annotations

import ast
import collections
import math
import re
import subprocess
import sys
import textwrap
from pathlib import Path

WIDTH = 100  # the longest line this writes; set to the project's lint limit
MAX_ENTRIES = 8
PY_ROOTS = ("", "ingest", "app", "tests")  # folders Python imports are resolved from
WEB_SRC = "web/src"  # what the "@/" import alias points at
API_PREFIX = "/api"  # where the API's routers are mounted
SCRIPT_EXT = (".ts", ".tsx", ".mjs", ".js", ".jsx")
SKIP = re.compile(r"(^|/)(node_modules|dist|ios|outdated)/|schema\.d\.ts$|\.min\.js$")
# Docs that list nearly every file (a backlog, a change log) say nothing about any one of them.
BROAD_DOCS = re.compile(r"(backlog|fixes|pending-changes|running-costs)\.md$|^docs/outdated/")
PATH_TOKEN = re.compile(r"[\w@.-]+(?:/[\w@.\[\]-]+)+\.(?:py|sh|sql|tsx?|mjs|js|ya?ml)\b")
MODULE_RUN = re.compile(r"-m\s+([a-zA-Z_][\w.]+)")
# A line runs a file when a program that takes a file comes before it; a path inside an echo or
# printf is only a message to the person reading the output.
# The word right before the path (flags skipped) must be a program that takes a file.
INVOKER = re.compile(r"""(^|[\s"'(;&|/])(bash|sh|source|\.|exec|node|npx|python[\d.]*["']?"""
                     r"""|["']?\$[({]?\w*PY\w*[)}]?["']?)\s+(-{1,2}[\w-]+\s+)*$""")  # fmt: skip
HEREDOC = re.compile(r"<<-?\s*[\"']?(\w+)[\"']?")
SQL_OBJECT = re.compile(r"(?:TABLE|VIEW)\s+(?:IF NOT EXISTS\s+)?`[^`]*\.(\w+)`", re.I)
DIRECTIVE = re.compile(r"eslint-(disable|enable)|@ts-(nocheck|ignore|expect-error|check)"
                       r"|prettier-ignore|@(vitest|jest)-environment|@jsx\w*")  # fmt: skip
TS_IMPORT = re.compile(
    r"""import\s+(?:type\s+)?(?P<clause>[^;'"]*?)\s*from\s*["'](?P<a>[^"']+)["']"""
    r"""|import\(\s*["'](?P<b>[^"']+)["']\s*\)"""
)
WEB_CALL = re.compile(r"""\b(?:GET|POST|PUT|PATCH|DELETE)\(\s*["'](/api/[^"']+)["']""")


def git_files(root: Path) -> list[str]:
    out = subprocess.run(["git", "ls-files"], capture_output=True, text=True, cwd=root).stdout
    return [f for f in out.splitlines() if f and not SKIP.search(f)]


def read(root: Path, name: str) -> str:
    try:
        return (root / name).read_text(encoding="utf-8")
    except (UnicodeDecodeError, OSError):
        return ""


def names_text(names, limit: int = 4) -> str:
    """'A, B, C and 3 more' from a counted or plain collection of names."""
    if isinstance(names, collections.Counter):
        ordered = [n for n, _ in names.most_common()]
    else:
        ordered = list(dict.fromkeys(names))
    ordered = [n for n in ordered if n and n != "*"]
    if not ordered:
        return ""
    shown = ", ".join(ordered[:limit])
    return shown + (f" and {len(ordered) - limit} more" if len(ordered) > limit else "")


class Repo:
    """Every relationship in the repo, read once: who uses whom, who runs whom, who mentions whom."""

    def __init__(self, root: Path):
        self.root = root
        self.files = git_files(root)
        self.tracked = set(self.files)
        self.text = {f: read(root, f) for f in self.files if self._is_text(f)}
        # uses[a][b] = the names file a takes from file b
        self.uses: dict[str, dict[str, collections.Counter]] = collections.defaultdict(dict)
        self.used_by: dict[str, dict[str, collections.Counter]] = collections.defaultdict(dict)
        self.runs: dict[str, dict[str, str]] = collections.defaultdict(dict)  # target -> runner
        self.runs_out: dict[str, set[str]] = collections.defaultdict(set)  # runner -> targets
        self.tables: dict[str, dict[str, str]] = collections.defaultdict(dict)  # sql -> user
        self.reads: dict[str, set[str]] = collections.defaultdict(set)  # code -> file it names
        self.read_by: dict[str, set[str]] = collections.defaultdict(set)
        self.docs: dict[str, collections.Counter] = collections.defaultdict(collections.Counter)
        self.serves: dict[str, str] = {}  # "/api/x" -> route file
        self.calls: dict[str, dict[str, set[str]]] = collections.defaultdict(dict)  # web -> route
        self.called_by: dict[str, dict[str, set[str]]] = collections.defaultdict(dict)
        for name in self.files:
            if name.endswith(".py"):
                self._python(name)
            elif name.endswith(SCRIPT_EXT):
                self._script(name)
        self._routes()
        self._mentions()
        self._sql()

    @staticmethod
    def _is_text(name: str) -> bool:
        return name.endswith((".py", ".sh", ".sql", ".md", ".yml", ".yaml", ".toml", *SCRIPT_EXT)) \
            or Path(name).name in ("Makefile", "Dockerfile", "pre-push") \
            or name.endswith("Dockerfile")  # fmt: skip

    def _link(self, user: str, used: str, names) -> None:
        if user == used:
            return
        self.uses[user].setdefault(used, collections.Counter()).update(names)
        self.used_by[used].setdefault(user, collections.Counter()).update(names)

    # ---- Python imports

    def _module_file(self, module: str, here: str = "") -> str | None:
        parts = module.split(".")
        for base in PY_ROOTS:
            stem = "/".join(filter(None, [base, *parts]))
            for candidate in (f"{stem}.py", f"{stem}/__init__.py"):
                if candidate in self.tracked:
                    return candidate
        return None

    def _python(self, name: str) -> None:
        try:
            tree = ast.parse(self.text.get(name, ""))
        except SyntaxError:
            return
        aliases: dict[str, str] = {}  # local name -> module file it stands for
        package = name.rsplit("/", 1)[0].replace("/", ".") if "/" in name else ""
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for a in node.names:
                    target = self._module_file(a.name)
                    if target:
                        aliases[a.asname or a.name.split(".")[-1]] = target
                        self._link(name, target, [])
            elif isinstance(node, ast.ImportFrom):
                module = node.module or ""
                if node.level:  # a relative import: count the dots up from this file's package
                    up = package.split(".")[: len(package.split(".")) - node.level + 1]
                    module = ".".join(filter(None, [*up, module]))
                for a in node.names:
                    sub = self._module_file(f"{module}.{a.name}") if module else None
                    if sub:  # `from api import store`: the name is itself a file
                        aliases[a.asname or a.name] = sub
                        self._link(name, sub, [])
                    elif target := self._module_file(module):
                        self._link(name, target, [a.name])
        if aliases:  # which of a module's names are used: `store.Store` -> Store
            for node in ast.walk(tree):
                if (isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name)
                        and node.value.id in aliases):  # fmt: skip
                    self._link(name, aliases[node.value.id], [node.attr])

    # ---- TypeScript / JavaScript imports and API calls

    def _script_file(self, spec: str, here: str) -> str | None:
        if spec.startswith("@/"):
            stem = f"{WEB_SRC}/{spec[2:]}"
        elif spec.startswith("."):
            parts = here.split("/")[:-1]
            for piece in spec.split("/"):
                if piece == "..":
                    parts = parts[:-1]
                elif piece != ".":
                    parts.append(piece)
            stem = "/".join(parts)
        else:
            return None
        for end in ("", ".ts", ".tsx", ".mjs", ".js", "/index.ts", "/index.tsx"):
            if stem + end in self.tracked:
                return stem + end
        return None

    def _script(self, name: str) -> None:
        text = self.text.get(name, "")
        for found in TS_IMPORT.finditer(text):
            target = self._script_file(found.group("a") or found.group("b"), name)
            if not target:
                continue
            clause = found.group("clause") or ""
            inner = re.search(r"\{([^}]*)\}", clause)
            names = [n.split(" as ")[0].replace("type ", "").strip()
                     for n in inner.group(1).split(",")] if inner else []  # fmt: skip
            default = re.match(r"\s*([A-Za-z_$][\w$]*)\s*(,|$)", clause)
            if default:
                names.append(default.group(1))
            self._link(name, target, [n for n in names if n])

    def _routes(self) -> None:
        """Pairs each web call to "/api/x" with the Python file whose router serves it."""
        for name in self.files:
            text = self.text.get(name, "")
            if not name.endswith(".py") or "APIRouter(" not in text:
                continue
            prefix = re.search(r"""APIRouter\([^)]*prefix\s*=\s*["']([^"']*)["']""", text)
            base = API_PREFIX + (prefix.group(1) if prefix else "")
            for route in re.finditer(
                r"""@\w+\.(?:get|post|put|patch|delete)\(\s*["']([^"']*)["']""", text
            ):
                self.serves.setdefault(base + route.group(1), name)
        for name in self.files:
            if not name.endswith(SCRIPT_EXT):
                continue
            for call in WEB_CALL.finditer(self.text.get(name, "")):
                route = self.serves.get(call.group(1))
                if route:
                    self.calls[name].setdefault(route, set()).add(call.group(1))
                    self.called_by[route].setdefault(name, set()).add(call.group(1))

    # ---- paths named in scripts, workflows, code and docs

    def _mentions(self) -> None:
        for name, text in self.text.items():
            is_doc = name.endswith(".md")
            runner = name.endswith((".sh", ".yml", ".yaml", "Dockerfile", "pre-push")) \
                or Path(name).name == "Makefile"  # fmt: skip
            until = None  # inside a heredoc: text for a file or a person, not commands
            for line in text.splitlines():
                if until is not None:
                    until = None if line.strip() == until else until
                    continue
                if runner and (start := HEREDOC.search(line)):
                    until = start.group(1)
                found = {m.group(0): m.start() for m in PATH_TOKEN.finditer(line)}
                targets = {t for t in found if t in self.tracked}
                for module in MODULE_RUN.finditer(line):
                    if target := self._module_file(module.group(1)):
                        targets.add(target)
                        found[target] = module.start()
                targets.discard(name)
                if not targets:
                    continue
                comment = line.lstrip().startswith(("#", "//", "*", "--"))
                for target in targets:
                    if is_doc:
                        if not BROAD_DOCS.search(name):
                            self.docs[target][name] += 1
                    elif runner and not comment:
                        before = line[: found[target]]
                        # an odd number of quotes before it: the path sits inside a message
                        if before.count('"') % 2 or before.count("'") % 2 or not INVOKER.search(before):
                            continue
                        self.runs[target].setdefault(name, line.strip())
                        self.runs_out[name].add(target)
                    elif not comment and not runner and target not in self.uses.get(name, {}):
                        # a path in a string on a code line: the code opens or runs that file
                        if target.endswith((".sql", ".sh", ".yaml", ".yml", ".mjs")):
                            self.reads[name].add(target)
                            self.read_by[target].add(name)

    def _sql(self) -> None:
        """Pairs each SQL file with the code that loads it by name or queries what it defines."""
        code = [f for f in self.text if f.endswith((".py", ".sql"))]
        for name in self.files:
            if not name.endswith(".sql"):
                continue
            stem = Path(name).stem
            objects = set(SQL_OBJECT.findall(self.text.get(name, "")))
            # `{dataset}.league_settings`: a table named after a filled-in data set is a query,
            # where the bare word could be any variable called the same thing.
            queries = [(o, re.compile(r"\}\." + re.escape(o) + r"\b")) for o in sorted(objects)]
            loads = re.compile(r"""["']""" + re.escape(stem) + r"""["']""")
            for user in code:
                if user == name:
                    continue
                text = self.text[user]
                if loads.search(text):
                    self.tables[name][user] = "loads this file by its name."
                    continue
                hit = next((o for o, pattern in queries if pattern.search(text)), None)
                if hit:
                    self.tables[name][user] = f"queries `{hit}`, which this file defines."

    # ---- one file's list

    def related(self, name: str) -> list[tuple[str, str]]:
        """(path, reason) pairs for one file, most useful first, at most MAX_ENTRIES."""
        out: list[tuple[str, str]] = []
        seen: set[str] = set()
        is_test = bool(re.search(r"(^|/)(tests?|e2e)/|\.test\.|(^|/)test_", name))

        def add(path: str, reason: str) -> None:
            if path not in seen and path != name and len(out) < MAX_ENTRIES:
                seen.add(path)
                out.append((path, reason))

        def tests_of(users: dict) -> list[str]:
            return [u for u in users if re.search(r"(^|/)tests?/|\.test\.|(^|/)test_", u)]

        uses = self.uses.get(name, {})

        def weight(used: str) -> tuple:
            # Many names taken from a file means it matters here; a file half the repo imports
            # (a button, a logger) is one the reader already knows, so it counts for less.
            popular = 1 + math.log10(1 + len(self.used_by.get(used, {})))
            return (-len(uses[used]) / popular, used)

        ranked_uses = sorted(uses, key=weight)
        if is_test:  # a test's first entries are what it tests
            stem = re.sub(r"^test_|\.test$|_test$", "", Path(name).stem).lower()
            targets = [u for u in ranked_uses if u not in tests_of(uses)]
            targets.sort(key=lambda u: Path(u).stem.lower() != stem)
            for target in targets[:3]:
                what = names_text(uses[target])
                if Path(target).stem.lower() == stem:
                    add(target, f"the code under test{': ' + what if what else ''}.")
                else:
                    add(target, f"this test uses its {what}." if what else "imported here.")

        for runner in sorted(self.runs.get(name, {}), key=runner_rank)[:2]:
            verb = "calls this script" if name.endswith(".sh") else "runs this file"
            add(runner, f"{verb}.")

        for route, paths in sorted(self.calls.get(name, {}).items(), key=lambda i: -len(i[1]))[:2]:
            add(route, f"the API routes this file calls ({names_text(sorted(paths), 2)}).")
        callers = self.called_by.get(name, {})
        self._group(add, callers, lambda u: f"calls {names_text(sorted(callers[u]), 2)} here.",
                    "call this file's routes")  # fmt: skip

        if not is_test:
            for target in [u for u in ranked_uses if u not in tests_of(uses)][:3]:
                what = names_text(uses[target])
                add(target, f"this file uses its {what}." if what else "imported here.")

        for target in sorted(self.runs_out.get(name, ()))[:3]:
            add(target, "this script runs it.")
        for target in sorted(self.reads.get(name, ()))[:2]:
            add(target, "named by path in this file's code.")
        for reader in sorted(self.read_by.get(name, ()))[:2]:
            add(reader, "names this file by path in its code.")
        users_of_sql = self.tables.get(name, {})
        loaders = sorted(u for u, why in users_of_sql.items() if why.startswith("loads"))
        for user in loaders[:2]:
            add(user, users_of_sql[user])
        rest = {u: w for u, w in users_of_sql.items() if u not in loaders}
        if len(rest) <= 3:
            for user in sorted(rest):
                add(user, rest[user])
        else:
            folders = collections.Counter(u.rsplit("/", 1)[0] + "/*" + Path(u).suffix for u in rest)
            for key, count in folders.most_common(3):
                if count == 1:  # one file in that folder: name it, with what it queries
                    user = next(u for u in rest if u.rsplit("/", 1)[0] + "/" == key.split("*")[0])
                    add(user, rest[user])
                else:
                    add(key, f"{count} files there query what this file defines.")

        users = self.used_by.get(name, {})
        plain = {u: n for u, n in users.items() if u not in tests_of(users)}
        if not is_test:
            self._group(add, plain, lambda u: _uses_reason(plain[u]), "use this file")

        tests = tests_of(users)
        if tests and not is_test:
            stem = Path(name).stem.lower()
            real = re.compile(r"^test_|\.test$")
            tests.sort(key=lambda t: (stem not in Path(t).stem.lower(),
                                      not real.search(Path(t).stem), -len(users[t]), t))  # fmt: skip
            others = len(tests) - 1
            more = "" if not others else (
                " (1 more test file uses it too)" if others == 1
                else f" ({others} more test files use it too)")
            what = names_text(users[tests[0]], 3)
            if stem in Path(tests[0]).stem.lower():
                add(tests[0], f"tests this file{': ' + what if what else ''}{more}.")
            else:
                add(tests[0], f"a test that uses this file's {what or 'code'}{more}.")

        docs = self.docs.get(name)
        if docs:
            ranked = sorted(docs, key=lambda d: (-docs[d], d))
            # One mention among many docs says little; a doc that names the file repeatedly,
            # or the only doc that names it at all, is the one to open.
            if len(ranked) == 1 or docs[ranked[0]] >= 2:
                add(ranked[0], "the project doc that refers to this file.")
        return out

    def _group(self, add, users: dict, reason, verb: str) -> None:
        """Up to two users by name; more than that, one line per folder with a count."""
        if len(users) <= 2:
            for user in sorted(users):
                add(user, reason(user))
            return
        folders = collections.Counter()
        names: dict[str, collections.Counter] = collections.defaultdict(collections.Counter)
        for user, used in users.items():
            key = f"{user.rsplit('/', 1)[0]}/*{Path(user).suffix}" if "/" in user else user
            folders[key] += 1
            if isinstance(used, collections.Counter):
                names[key].update(used)
        for key, count in folders.most_common(2):
            if count == 1:
                user = next(u for u in users if u.rsplit("/", 1)[0] + "/" == key.split("*")[0])
                add(user, reason(user))
                continue
            what = ", ".join(n for n, _ in names[key].most_common(3) if n != "*")
            add(key, f"{count} files there {verb}{' (mostly ' + what + ')' if what else ''}.")


def _uses_reason(names: collections.Counter) -> str:
    what = names_text(names, 3)
    return f"uses this file's {what}." if what else "imports this file."


def runner_rank(path: str) -> tuple:
    order = (".github/", "deploy/", "Makefile", "scripts/")
    return (next((i for i, p in enumerate(order) if path.startswith(p)), len(order)), path)


# ---------------------------------------------------------------- writing the list into a header


def block(entries: list[tuple[str, str]], prefix: str) -> list[str]:
    """The list as comment lines, wrapped to WIDTH, each line starting with `prefix`."""
    lines = [f"{prefix}RELATED FILES".rstrip()]
    for path, reason in entries:
        wrapped = textwrap.wrap(f"- {path}: {reason}", WIDTH - len(prefix), subsequent_indent="  ",
                                break_long_words=False, break_on_hyphens=False)  # fmt: skip
        lines += [f"{prefix}{w}".rstrip() for w in wrapped]
    return lines


def has_list(text: str) -> bool:
    return any(re.match(r"^\W*RELATED FILES\W*$", ln) for ln in text.splitlines()[:400])


def write_python(text: str, entries) -> str | None:
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return None
    if not (tree.body and ast.get_docstring(tree, clean=False) is not None):
        return None
    doc = tree.body[0]
    lines = text.split("\n")
    last = doc.end_lineno - 1
    closing = lines[last]
    plain = closing.rstrip().endswith('"""') and lines[doc.lineno - 1].lstrip().startswith('"""')
    # A file that reads its own docstring (`__doc__`, usually as --help text) keeps the docstring
    # as it is: the list goes in `#` lines right under it.
    if "__doc__" in text or not plain:
        return "\n".join(lines[: last + 1] + ["", *block(entries, "# ")] + lines[last + 1 :])
    body = closing[: closing.rstrip().rfind('"""')]
    one_line = last == doc.lineno - 1
    head = lines[:last] + ([body.rstrip()] if body.strip() else [])
    if not body.strip() and head and not head[-1].strip():
        head = head[:-1]  # the header already ended on a blank line
    if one_line and len(body.rstrip()) > WIDTH:
        return None
    return "\n".join(head + ["", *block(entries, ""), '"""'] + lines[last + 1 :])


def write_script(text: str, entries) -> str | None:
    lines = text.split("\n")
    start = 1 if lines[0].startswith("#!") else 0
    # Comments that tools obey (`/* eslint-disable */`, `// @ts-nocheck`) are not the header and
    # must stay exactly as they are: the header is the first comment after them.
    while start < len(lines) and DIRECTIVE.search(lines[start]) and (
        lines[start].startswith("//") or "*/" in lines[start]
    ):
        start += 1
    if start >= len(lines):
        return None
    if not lines[start].startswith("/*"):
        # a header written as `//` lines (after a shebang, if any): the list joins the run
        return write_lines(text, entries, "//", start) if lines[start].startswith("//") else None
    end = next((i for i, ln in enumerate(lines) if i >= start and "*/" in ln), None)
    if end is None or any(DIRECTIVE.search(ln) for ln in lines[start : end + 1]):
        return None
    closing = lines[end]
    before = closing[: closing.index("*/")].rstrip()
    if closing[closing.index("*/") + 2 :].strip():
        return None  # code after the comment on the same line: leave for a hand edit
    head = lines[:end]
    if before.strip(" *"):  # text on the closing line (a one-line header): keep it as a line
        head.append(before if end > start else " * " + before.lstrip("/* "))
        if end == start:
            head = lines[:start] + ["/**", " * " + before.lstrip("/* ").strip()]
    return "\n".join(head + [" *", *block(entries, " * "), " */"] + lines[end + 1 :])


def write_lines(text: str, entries, marker: str, start: int | None = None) -> str | None:
    """Shell and SQL: the list is added to the end of the comment run that opens the file."""
    lines = text.split("\n")
    if start is None:
        start = 1 if lines[0].startswith("#!") else 0
    if marker == "#" and start == 0 and not lines[0].startswith("#"):
        return None
    end = start
    while end < len(lines) and lines[end].startswith(marker):
        end += 1
    if end == start:
        return None
    return "\n".join(lines[:end] + [marker, *block(entries, marker + " ")] + lines[end:])


def write(name: str, text: str, entries) -> str | None:
    if name.endswith(".py"):
        return write_python(text, entries)
    if name.endswith(SCRIPT_EXT):
        return write_script(text, entries)
    if name.endswith(".sh"):
        return write_lines(text, entries, "#")
    if name.endswith(".sql"):
        return write_lines(text, entries, "--")
    return None


def new_header(name: str, text: str, summary: str, entries) -> str | None:
    """A file with no header gets one: the summary given, then the list. None if it has one."""
    paragraphs = [p.strip() for p in summary.split("\n\n") if p.strip()]
    lines = text.split("\n")
    if name.endswith(".py"):
        if ast.get_docstring(ast.parse(text)) is not None:
            return None
        body: list[str] = []
        for i, paragraph in enumerate(paragraphs):
            wrapped = textwrap.wrap(('\"\"\"' if i == 0 else "") + paragraph, WIDTH)
            body += wrapped + [""]
        body += block(entries, "") if entries else []
        while body and not body[-1]:
            body.pop()
        start = 1 if lines[0].startswith("#!") else 0
        return "\n".join(lines[:start] + body + ['\"\"\"', ""] + lines[start:])
    if name.endswith(SCRIPT_EXT):
        start = 0
        # "use client" and the like must stay the first statement in the file
        while start < len(lines) and re.match(r"""^(#!|["']use \w+["'];?\s*$)""", lines[start]):
            start += 1
        if lines[start].startswith(("/*", "//")):
            return None
        body = ["/**"]
        for paragraph in paragraphs:
            body += [f" * {w}" for w in textwrap.wrap(paragraph, WIDTH - 3)] + [" *"]
        body = body + block(entries, " * ") if entries else body[:-1]
        gap = [""] if start and lines[start - 1].strip() else []
        return "\n".join(lines[:start] + gap + body + [" */"] + lines[start:])
    return None


def write_headers(repo: Repo, spec: Path) -> int:
    """`header SPEC.json`: {path: summary} -> a new header on each file that has none."""
    import json

    done = skipped = 0
    for name, summary in json.loads(spec.read_text()).items():
        text = repo.text.get(name)
        new = new_header(name, text, summary, repo.related(name)) if text else None
        if new is None:
            print(f"skipped (has a header, or not a kind this writes): {name}")
            skipped += 1
            continue
        (repo.root / name).write_text(new, encoding="utf-8")
        done += 1
    print(f"{done} headers written, {skipped} skipped")
    return 0


def main() -> int:
    if len(sys.argv) < 2 or sys.argv[1] not in ("show", "apply", "missing", "header"):
        print(__doc__)
        return 2
    root = Path(
        subprocess.run(["git", "rev-parse", "--show-toplevel"], capture_output=True, text=True)
        .stdout.strip()
    )  # fmt: skip
    repo = Repo(root)
    if sys.argv[1] == "header":
        return write_headers(repo, Path(sys.argv[2]))
    wanted = [str(Path(p).resolve().relative_to(root)) for p in sys.argv[2:]] or [
        f for f in repo.files if f.endswith((".py", ".sh", ".sql", *SCRIPT_EXT))
    ]
    done = no_header = nothing = already = 0
    for name in wanted:
        text = repo.text.get(name, "")
        if not text.strip():
            continue
        if has_list(text):
            already += 1
            continue
        entries = repo.related(name)
        if sys.argv[1] == "show":
            print(f"\n{name}\n" + "\n".join(block(entries, "  ")))
            continue
        new = write(name, text, entries) if entries else None
        if sys.argv[1] == "missing":
            if entries and new is None:
                print(name)
            continue
        if not entries:
            nothing += 1
        elif new is None:
            no_header += 1
        else:
            (root / name).write_text(new, encoding="utf-8")
            done += 1
    if sys.argv[1] == "apply":
        print(f"{done} lists written, {already} already had one, {no_header} have no header to "
              f"attach to (see `missing`), {nothing} have no relationship this tool can verify")  # fmt: skip
    return 0


if __name__ == "__main__":
    sys.exit(main())
