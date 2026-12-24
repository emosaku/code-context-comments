#!/usr/bin/env python3
"""Proves a commenting pass changed comments and nothing else, and that headers point at real files.

Part of the code-context-comments skill (../SKILL.md): run after commenting, before committing
or merging. Reads git only; never edits a file.

    python3 check_comments.py changed [BASE]    # default BASE: HEAD (compares the working tree)
    python3 check_comments.py related [PATH..]  # default: every tracked source file

`changed` compares each changed file with its BASE version:
  * Python: the syntax trees must match once docstrings are taken out. Docstrings that code
    reads at run time (see RUNTIME_DOC) are listed separately, because those are behavior.
  * TypeScript / JavaScript: both versions are compiled with comments removed (the project's
    own `typescript` package) and the output must match.
  * Shell, SQL, YAML, TOML, Makefile, Dockerfile, CSS: every changed line must be a whole-line
    comment or blank. A comment added at the end of a code line is reported for a look by eye.
In every kind of file, a line holding a linter or type-checker directive (`# noqa`,
`// eslint-disable`, `// @ts-expect-error`...) must be word for word the same before and after.
`related` reads each file's RELATED FILES list and names every path that does not exist.

Exit code 1 when anything is reported as changed or missing, else 0.
"""

from __future__ import annotations

import ast
import json
import re
import subprocess
import sys
from pathlib import Path

PY = {".py"}
TS = {".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs"}
# Whole-line comment marker per file kind, for the kinds with no parser here.
LINE_COMMENT = {
    ".sh": "#", ".bash": "#", ".zsh": "#", ".yaml": "#", ".yml": "#", ".toml": "#",
    ".sql": "--", ".css": None, "Makefile": "#", "Dockerfile": "#",
}  # fmt: skip
# A docstring is behavior when the program reads it: `__doc__` (argparse help text), a web
# route's docstring (FastAPI puts it in the OpenAPI schema), a data model's (JSON schema).
RUNTIME_DOC = re.compile(r"__doc__")
ROUTE_DECORATOR = re.compile(r"\b(router|app|api)\.(get|post|put|patch|delete|websocket)\b")
# Comments that tools obey. A parser sees them as plain comments, so the code compares equal
# even when one was moved, reworded or swallowed by a neighbouring comment and stopped working
# (`/* eslint-disable */` merged into a header block switched a file's lint back on).
DIRECTIVE = re.compile(
    r"eslint-(disable|enable)|@ts-(nocheck|ignore|expect-error|check)|prettier-ignore"
    r"|istanbul ignore|c8 ignore|@(vitest|jest)-environment|@jsx\w*|noinspection"
    r"|#\s*noqa|type:\s*ignore|fmt:\s*(skip|off|on)|pragma:|pylint:|shellcheck\s|isort:"
)
RELATED_HEADING = re.compile(r"^\W*RELATED FILES\W*$", re.I)
# "- path: reason", after the comment marker a language puts on each line (" * ", "# ", "-- ")
RELATED_ENTRY = re.compile(r"^\s*(?:\*|#|--|//)?\s*-\s+`?([\w./@\[\]()+-]+?)`?\s*(:|$)")
HEADER_LINES = 400  # a header's list is near the top; reading further finds other lists


def git(*args: str, cwd: Path | None = None) -> str:
    """Runs git and returns its output; empty string when git fails (a file new in this change)."""
    done = subprocess.run(["git", *args], capture_output=True, text=True, cwd=cwd)
    return done.stdout if done.returncode == 0 else ""


def kind(path: Path) -> str:
    """The key this file is checked under: its suffix, or its name for Makefile/Dockerfile."""
    return path.name if path.name in LINE_COMMENT else path.suffix


# ---------------------------------------------------------------- Python


def strip_docstrings(tree: ast.AST) -> dict[str, str]:
    """Removes every docstring from the tree in place and returns them by owner name."""
    docs: dict[str, str] = {}
    for node in ast.walk(tree):
        if not isinstance(node, ast.Module | ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef):
            continue
        doc = ast.get_docstring(node, clean=False)
        if doc is None:
            continue
        docs[getattr(node, "name", "<module>")] = doc
        # A body can't be empty, so a function that was only a docstring keeps a `pass`.
        node.body = node.body[1:] or [ast.Pass()]
    return docs


def runtime_read(name: str, tree: ast.Module, source: str) -> str | None:
    """Why the program would read this docstring at run time, or None when nothing does."""
    if name == "<module>":
        return "the file reads __doc__ (help text)" if RUNTIME_DOC.search(source) else None
    for node in ast.walk(tree):
        if getattr(node, "name", None) != name:
            continue
        if isinstance(node, ast.ClassDef) and node.bases:
            return "a class with a base (a data model's docstring lands in the API schema)"
        for dec in getattr(node, "decorator_list", []):
            if ROUTE_DECORATOR.search(ast.unparse(dec)):
                return "a web route (its docstring lands in the API schema)"
    return None


def check_python(old: str, new: str) -> tuple[list[str], list[str]]:
    """Returns (code differences, docstring changes that are behavior)."""
    try:
        old_tree, new_tree = ast.parse(old), ast.parse(new)
    except SyntaxError as err:
        return [f"does not parse: {err}"], []
    shape = ast.parse(new)  # an untouched copy: strip_docstrings edits the tree it is given
    old_docs, new_docs = strip_docstrings(old_tree), strip_docstrings(new_tree)
    code = [] if ast.dump(old_tree) == ast.dump(new_tree) else ["code differs (not only comments)"]
    docs = []
    for name in sorted(set(old_docs) | set(new_docs)):
        if old_docs.get(name) == new_docs.get(name):
            continue
        why = runtime_read(name, shape, new)
        if why:
            docs.append(f"docstring of {name} changed: {why}")
    return code, docs


# ---------------------------------------------------------------- TypeScript / JavaScript

NODE_STRIP = """
const ts = require(process.argv[1]);
const pairs = JSON.parse(require('fs').readFileSync(0, 'utf8'));
// react-jsx drops a JSX comment child ({/* note */}) from the output, so adding one is not a change
const out = (s, name) => ts.transpileModule(s, {compilerOptions: {removeComments: true,
  jsx: ts.JsxEmit.ReactJSX, target: ts.ScriptTarget.ESNext, module: ts.ModuleKind.ESNext},
  fileName: name}).outputText;
const verdict = ([a, b, name]) => {
  try { return out(a, name) === out(b, name) ? 'same' : 'differs'; }
  catch (err) { return 'error: ' + String(err).slice(0, 120); }
};
process.stdout.write(JSON.stringify(pairs.map(verdict)));
"""


def find_typescript(start: Path, root: Path) -> Path | None:
    """The nearest node_modules/typescript at or above the file, inside the repo."""
    for folder in [start, *start.parents]:
        candidate = folder / "node_modules" / "typescript"
        if candidate.exists():
            return candidate
        if folder == root:
            break
    # A folder with no packages of its own (a browser extension next to the web app) is
    # compiled with whichever typescript the repo does have.
    return next(iter(sorted(root.glob("*/node_modules/typescript"))), None)


def check_scripts(pairs: list[tuple[str, str, Path]], root: Path) -> dict[Path, list[str] | None]:
    """Code differences per file ((old, new, path) in), None where no typescript package was found.

    One node process per typescript package, however many files: starting node per file made a
    whole-repo check take minutes."""
    by_package: dict[Path | None, list[tuple[str, str, Path]]] = {}
    for pair in pairs:
        by_package.setdefault(find_typescript(pair[2].parent, root), []).append(pair)
    out: dict[Path, list[str] | None] = {}
    for package, group in by_package.items():
        if package is None:
            out.update({path: None for _, _, path in group})
            continue
        done = subprocess.run(
            ["node", "-e", NODE_STRIP, str(package)],
            input=json.dumps([[old, new, path.name] for old, new, path in group]),
            capture_output=True, text=True,
        )  # fmt: skip
        if done.returncode != 0:
            failed = [f"could not compile: {done.stderr.strip().splitlines()[-1:]}"]
            out.update({path: failed for _, _, path in group})
            continue
        for (_, _, path), verdict in zip(group, json.loads(done.stdout), strict=True):
            if verdict == "same":
                out[path] = []
            elif verdict == "differs":
                out[path] = ["code differs (not only comments)"]
            else:
                out[path] = [f"could not compile ({verdict})"]
    return out


# ---------------------------------------------------------------- everything else


def check_lines(old: str, new: str, marker: str | None) -> list[str]:
    """Names each changed line that is not blank or a whole-line comment."""
    import difflib

    def is_comment(line: str) -> bool:
        text = line.strip()
        if not text:
            return True
        if marker is None:  # CSS: block comments only
            return text.startswith(("/*", "*")) or text.endswith("*/")
        # `#!` is the shebang: which program runs the file, not a comment
        return text.startswith(marker) and not text.startswith("#!")

    bad = []
    for line in difflib.unified_diff(old.splitlines(), new.splitlines(), lineterm="", n=0):
        if line.startswith(("+++", "---", "@@")):
            continue
        if not is_comment(line[1:]):
            bad.append(f"changed code line: {line[:90]}")
    return bad


def check_directives(old: str, new: str) -> list[str]:
    """Names each directive line that is not word for word the same in both versions."""
    import collections

    def lines(text: str) -> collections.Counter:
        return collections.Counter(ln.strip() for ln in text.splitlines() if DIRECTIVE.search(ln))

    before, after = lines(old), lines(new)
    gone = [f"directive line removed or changed: {ln[:80]}" for ln in (before - after)]
    added = [f"directive line added: {ln[:80]}" for ln in (after - before)]
    return gone + added


# ---------------------------------------------------------------- commands


def changed(base: str) -> int:
    """Checks every file that differs from BASE. Returns the number of files with a problem."""
    root = Path(git("rev-parse", "--show-toplevel").strip())
    names = git("diff", "--name-only", base, cwd=root).split()
    names += git("ls-files", "--others", "--exclude-standard", cwd=root).split()
    problems = unchecked = clean = 0
    versions: dict[str, tuple[str, str]] = {}
    for name in sorted(set(names)):
        path = root / name
        if not path.is_file():
            print(f"REMOVED    {name}")
            problems += 1
            continue
        versions[name] = (git("show", f"{base}:{name}", cwd=root), path.read_text(errors="replace"))
    scripts = check_scripts(
        [(old, new, root / n) for n, (old, new) in versions.items() if Path(n).suffix in TS], root
    )
    for name, (old, new) in versions.items():
        path = root / name
        notes: list[str] | None
        warnings: list[str] = []
        if path.suffix in PY:
            notes, warnings = check_python(old, new)
        elif path.suffix in TS:
            notes = scripts[path]
        elif kind(path) in LINE_COMMENT:
            notes = check_lines(old, new, LINE_COMMENT[kind(path)])
        else:
            notes = None
        if notes is None:
            print(f"NOT CHECKED {name} (no checker for this kind of file: read its diff)")
            unchecked += 1
            continue
        notes = notes + check_directives(old, new) if old else notes
        for note in notes:
            print(f"CHANGED    {name}: {note}")
        for note in warnings:
            print(f"BEHAVIOR   {name}: {note}")
        problems += bool(notes or warnings)
        clean += not (notes or warnings)
    print(f"\n{clean} comment-only, {problems} with something to look at, {unchecked} not checked")
    return problems


def related(paths: list[str]) -> int:
    """Checks every RELATED FILES entry names a real path. Returns how many do not."""
    root = Path(git("rev-parse", "--show-toplevel").strip())
    files = [Path(p).resolve() for p in paths] or [
        root / n for n in git("ls-files", cwd=root).splitlines()
    ]
    missing = with_list = 0
    for path in files:
        if not path.is_file() or path.suffix not in PY | TS | set(LINE_COMMENT):
            continue
        entries, inside = [], False
        for line in path.read_text(errors="replace").splitlines()[:HEADER_LINES]:
            if RELATED_HEADING.match(line):
                inside = True
            elif inside and (found := RELATED_ENTRY.match(line)):
                entries.append(found.group(1))
            elif inside and not line.strip(" \t#*/-\"'"):
                # a blank line ends the list once it has entries; before that it is spacing
                inside = not entries
        with_list += bool(entries)
        for entry in entries:
            # `web/src/pages/` (a folder) and `api/routes/*.py` (a group) are allowed entries
            target = entry.split("*")[0]
            if not (root / target).exists():
                print(f"MISSING    {path.relative_to(root)}: {entry}")
                missing += 1
    print(f"\n{with_list} files with a RELATED FILES list, {missing} entries that do not exist")
    return missing


def main() -> int:
    if len(sys.argv) < 2 or sys.argv[1] not in ("changed", "related"):
        print(__doc__)
        return 2
    if sys.argv[1] == "changed":
        return 1 if changed(sys.argv[2] if len(sys.argv) > 2 else "HEAD") else 0
    return 1 if related(sys.argv[2:]) else 0


if __name__ == "__main__":
    sys.exit(main())
