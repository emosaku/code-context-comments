#!/usr/bin/env python3
"""Puts written descriptions and key-line comments into the code, and refuses any that change it.

Part of the code-context-comments skill (../SKILL.md, sections 3 and 4). The descriptions are
written by whoever read the code (see digest.py); this only places them: the right comment form
for the language, the right indentation, wrapped to the line limit. Every file is compared with
its original before it is written, and a file whose code would differ is left untouched.

    python3 annotate.py SPEC..       # apply the spec files
    python3 annotate.py --dry SPEC   # say what would happen, write nothing

A spec is plain text:

    ## path/from/repo/root.py
    @ function_or_class_name        (Class.method for a method)
    What it does, in a sentence or two.
    > text found on exactly one line of the file
    Why that line is the way it is.

`@` adds a description. In Python that is a docstring, except where the program reads
docstrings (a web route, a class with a base such as a data model) or the body shares the `def`
line: there it becomes `#` lines above. A function that already has a description is skipped.
`>` adds a comment above the one line that contains the text.

RELATED FILES
- scripts/digest.py: prints the undescribed functions this is fed descriptions for.
- scripts/check_comments.py: its comparisons are used here, file by file, before writing.
"""

from __future__ import annotations

import ast
import re
import subprocess
import sys
import textwrap
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import check_comments as check  # noqa: E402
from digest import DECLARATION  # noqa: E402

WIDTH = 100
SCRIPT_EXT = (".ts", ".tsx", ".mjs", ".js", ".jsx")
LINE_MARK = {".sh": "#", ".yaml": "#", ".yml": "#", ".toml": "#", ".sql": "--"}


def parse_spec(text: str) -> dict[str, list[tuple[str, str, str]]]:
    """{path: [(kind, key, words)]} where kind is "@" (a description) or ">" (a line comment)."""
    out: dict[str, list[tuple[str, str, str]]] = {}
    path = None
    for raw in text.splitlines():
        if raw.startswith("## "):
            path = raw[3:].strip()
            out.setdefault(path, [])
        elif raw[:2] in ("@ ", "> ") and path:
            out[path].append((raw[0], raw[2:].strip(), ""))
        elif raw.strip() and path and out[path]:
            kind, key, words = out[path][-1]
            out[path][-1] = (kind, key, f"{words} {raw.strip()}".strip())
    return out


def wrap(words: str, prefix: str, indent: str) -> list[str]:
    width = max(40, WIDTH - len(indent) - len(prefix))
    return [f"{indent}{prefix}{w}".rstrip() for w in textwrap.wrap(
        words, width, break_long_words=False, break_on_hyphens=False)]  # fmt: skip


def leading(line: str) -> str:
    return line[: len(line) - len(line.lstrip())]


def anchor_line(lines: list[str], key: str) -> int | str:
    hits = [i for i, ln in enumerate(lines) if key in ln]
    if len(hits) != 1:
        return f"`{key[:50]}` is on {len(hits)} lines, need exactly 1"
    return hits[0]


# ---------------------------------------------------------------- Python


def python_nodes(tree: ast.AST) -> dict[str, ast.AST]:
    found: dict[str, ast.AST] = {}

    def walk(node: ast.AST, prefix: str) -> None:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
                found.setdefault(f"{prefix}{child.name}", child)
                walk(child, f"{prefix}{child.name}.")

    walk(tree, "")
    return found


def annotate_python(text: str, items) -> tuple[str, list[str]]:
    lines = text.split("\n")
    nodes = python_nodes(ast.parse(text))
    inserts: list[tuple[int, list[str]]] = []  # (line index to insert before, new lines)
    notes: list[str] = []
    for kind, key, words in items:
        if kind == ">":
            at = anchor_line(lines, key)
            if isinstance(at, str):
                notes.append(at)
            else:
                inserts.append((at, wrap(words, "# ", leading(lines[at]))))
            continue
        node = nodes.get(key)
        if node is None:
            notes.append(f"no function or class named {key}")
            continue
        if ast.get_docstring(node) is not None:
            notes.append(f"{key} already has a description")
            continue
        first = min([node.lineno, *(d.lineno for d in node.decorator_list)]) - 1
        body = node.body[0]
        body_first = min([body.lineno, *(d.lineno for d in getattr(body, "decorator_list", []))])
        routed = any(check.ROUTE_DECORATOR.search(ast.unparse(d)) for d in node.decorator_list)
        based = isinstance(node, ast.ClassDef) and bool(node.bases or node.keywords)
        # The program can read a route's or a data model's docstring, so those get `#` lines.
        # So does a body on the `def` line itself, which has no line to put a docstring on.
        if routed or based or body_first == node.lineno or body_first - 1 <= node.lineno - 1:
            inserts.append((first, wrap(words, "# ", leading(lines[first]))))
            continue
        indent = leading(lines[body.lineno - 1])
        safe = words.replace("\\", "\\\\").replace('"""', "'''")
        if safe.endswith('"'):
            safe += " "
        one = f'{indent}"""{safe}"""'
        if len(one) <= WIDTH:
            doc = [one]
        else:
            # three characters narrower: the opening quotes share the first line
            wrapped = wrap(safe, "", indent + "   ")
            if len(wrapped) == 1:
                # Too long for one line with both sets of quotes, yet short enough that the
                # formatter would pull the closing quotes up beside it: break it earlier.
                wrapped = wrap(safe, "", indent + " " * 10)
            doc = [f'{indent}"""{wrapped[0].strip()}',
                   *(f"{indent}{w.strip()}" for w in wrapped[1:]), f'{indent}"""']  # fmt: skip
        inserts.append((body_first - 1, doc))
    for at, new in sorted(inserts, key=lambda i: -i[0]):
        lines[at:at] = new
    return "\n".join(lines), notes


# ---------------------------------------------------------------- TypeScript / JavaScript


def annotate_script(text: str, items, anchors: bool = True) -> tuple[str, list[str]]:
    lines = text.split("\n")
    inserts: list[tuple[int, list[str]]] = []
    notes: list[str] = []
    for kind, key, words in items:
        if kind == ">":
            if not anchors:
                continue
            at = anchor_line(lines, key)
            if isinstance(at, str):
                notes.append(at)
            else:
                inserts.append((at, wrap(words, "// ", leading(lines[at]))))
            continue
        at = next((i for i, ln in enumerate(lines)
                   if (m := DECLARATION.match(ln)) and not m.group("indent")
                   and key in m.group("fn", "const", "wrapped", "cls", "type")), None)  # fmt: skip
        if at is None:
            notes.append(f"no top-level declaration named {key}")
            continue
        above = next((ln.strip() for ln in reversed(lines[:at]) if ln.strip()), "")
        if above.endswith("*/") or above.startswith("//"):
            notes.append(f"{key} already has a comment above it")
            continue
        safe = words.replace("*/", "* /")
        one = f"/** {safe} */"
        if len(one) <= WIDTH:
            inserts.append((at, [one]))
        else:
            inserts.append((at, ["/**", *wrap(safe, " * ", ""), " */"]))
    for at, new in sorted(inserts, key=lambda i: -i[0]):
        lines[at:at] = new
    return "\n".join(lines), notes


def annotate_lines(text: str, items, marker: str) -> tuple[str, list[str]]:
    lines = text.split("\n")
    inserts, notes = [], []
    for kind, key, words in items:
        at = anchor_line(lines, key if kind == ">" else f"{key}()")
        if isinstance(at, str):
            notes.append(at)
        else:
            inserts.append((at, wrap(words, f"{marker} ", leading(lines[at]))))
    for at, new in sorted(inserts, key=lambda i: -i[0]):
        lines[at:at] = new
    return "\n".join(lines), notes


# ---------------------------------------------------------------- applying a spec


def main() -> int:
    args = [a for a in sys.argv[1:] if a != "--dry"]
    dry = "--dry" in sys.argv
    if not args:
        print(__doc__)
        return 2
    root = Path(subprocess.run(["git", "rev-parse", "--show-toplevel"], capture_output=True,
                               text=True).stdout.strip())  # fmt: skip
    spec: dict[str, list[tuple[str, str, str]]] = {}
    for arg in args:
        for path, items in parse_spec(Path(arg).read_text()).items():
            spec.setdefault(path, []).extend(items)
    results: dict[str, tuple[str, str]] = {}  # path -> (old, new)
    scripts: dict[str, list] = {}
    written = placed = refused = 0
    for name, items in spec.items():
        path = root / name
        if not path.is_file():
            print(f"NO FILE    {name}")
            continue
        old = path.read_text(encoding="utf-8")
        try:
            if name.endswith(".py"):
                new, notes = annotate_python(old, items)
                code, behavior = check.check_python(old, new)
                problems = code + behavior
            elif name.endswith(SCRIPT_EXT):
                new, notes = annotate_script(old, items)
                problems = []
                scripts[name] = items
            elif path.suffix in LINE_MARK:
                new, notes = annotate_lines(old, items, LINE_MARK[path.suffix])
                problems = check.check_lines(old, new, LINE_MARK[path.suffix])
            else:
                print(f"NOT A KIND THIS WRITES  {name}")
                continue
        except SyntaxError as err:
            print(f"REFUSED    {name}: does not parse ({err})")
            refused += 1
            continue
        problems += check.check_directives(old, new)
        for note in notes:
            print(f"skipped    {name}: {note}")
        if problems:
            print(f"REFUSED    {name}: {problems[0]}")
            refused += 1
            continue
        results[name] = (old, new)
        placed += len(items) - len(notes)
    # TypeScript is compiled in one go; a file that differs is retried without its line comments
    # (a `//` inside JSX markup or a template string is text, not a comment).
    verdicts = check.check_scripts([(results[n][0], results[n][1], root / n)
                                    for n in scripts if n in results], root)  # fmt: skip
    for name in [n for n in scripts if n in results]:
        if verdicts[root / name] == []:
            continue
        old = results[name][0]
        new, _ = annotate_script(old, scripts[name], anchors=False)
        again = check.check_scripts([(old, new, root / name)], root)[root / name]
        dropped = sum(1 for kind, _, _ in scripts[name] if kind == ">")
        if again == []:
            print(f"partly     {name}: {dropped} line comments left out (they changed the code)")
            results[name] = (old, new)
            placed -= dropped
        else:
            print(f"REFUSED    {name}: {again}")
            del results[name]
            refused += 1
    for name, (old, new) in results.items():
        if new != old and not dry:
            (root / name).write_text(new, encoding="utf-8")
        written += new != old
    print(f"\n{placed} comments placed in {written} files, {refused} files refused"
          f"{' (dry run: nothing written)' if dry else ''}")  # fmt: skip
    return 1 if refused else 0


if __name__ == "__main__":
    sys.exit(main())
