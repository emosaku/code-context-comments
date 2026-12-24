#!/usr/bin/env python3
"""Prints the functions and classes that still have no description, with their code, to read.

Part of the code-context-comments skill (../SKILL.md, section 3). Reading whole files to find
the few hundred lines that need a description wastes most of the reading; this prints only
those, each with its file's opening line for context, and leaves out what the skill exempts
(tests named for their case, short inner helpers, generated files).

    python3 digest.py count [PATH..]          # how many are left, per folder
    python3 digest.py show PATH.. [--max N]   # the code to read (N body lines each, default 40)

RELATED FILES
- scripts/annotate.py: takes the descriptions written after reading this and puts them in place.
- scripts/check_comments.py: proves afterwards that only comments changed.
"""

from __future__ import annotations

import ast
import collections
import re
import subprocess
import sys
from pathlib import Path

SKIP = re.compile(r"(^|/)(node_modules|dist|ios|outdated|tests?|e2e)/|schema\.d\.ts$|\.test\.|\.min\.")
SCRIPT_EXT = (".ts", ".tsx", ".mjs", ".js", ".jsx")
SHORT = 5  # an inner helper this short, next to its only caller, reads faster than a comment
# a TypeScript declaration that can carry a description: functions, components, classes, types
DECLARATION = re.compile(
    r"^(?P<indent>\s*)(?:export\s+)?(?:default\s+)?(?:declare\s+)?(?:abstract\s+)?"
    r"(?:(?:async\s+)?function\*?\s+(?P<fn>[A-Za-z_$][\w$]*)"
    r"|(?:const|let)\s+(?P<const>[A-Za-z_$][\w$]*)\s*(?::[^=]+)?=\s*(?:async\s*)?"
    r"(?:\([^)]*\)|[A-Za-z_$][\w$]*)\s*(?::[^=]+)?=>"
    r"|(?:const|let)\s+(?P<wrapped>[A-Za-z_$][\w$]*)\s*=\s*(?:React\.)?"
    r"(?:forwardRef|memo)\b"
    r"|class\s+(?P<cls>[A-Za-z_$][\w$]*)"
    r"|(?:type|interface|enum)\s+(?P<type>[A-Za-z_$][\w$]*))"
)


def files(paths: list[str]) -> list[str]:
    out = subprocess.run(["git", "ls-files", *paths], capture_output=True, text=True).stdout
    return [f for f in out.splitlines() if not SKIP.search(f)]


def python_targets(text: str) -> list[tuple[str, int, int, str]]:
    """(qualified name, first line, last line, kind) of each def or class with no docstring."""
    out = []

    def walk(node: ast.AST, prefix: str, inside_function: bool) -> None:
        for child in ast.iter_child_nodes(node):
            if not isinstance(child, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
                continue
            name = f"{prefix}{child.name}"
            is_class = isinstance(child, ast.ClassDef)
            length = child.end_lineno - child.lineno + 1
            dunder = child.name.startswith("__") and child.name.endswith("__")
            wanted = ast.get_docstring(child) is None and not child.name.startswith("test_")
            if (inside_function and length <= SHORT) or (dunder and length <= 15):
                wanted = False
            if wanted:
                first = min([child.lineno, *(d.lineno for d in child.decorator_list)])
                out.append((name, first, child.end_lineno, "class" if is_class else "def"))
            walk(child, f"{name}.", inside_function or not is_class)

    walk(ast.parse(text), "", False)
    return out


def script_targets(text: str) -> list[tuple[str, int, int, str]]:
    """The same for TypeScript and JavaScript: top-level declarations with no comment above."""
    lines = text.split("\n")
    out = []
    for i, line in enumerate(lines):
        found = DECLARATION.match(line)
        if not found or found.group("indent"):
            continue
        name = next(g for g in found.group("fn", "const", "wrapped", "cls", "type") if g)
        above = next((ln.strip() for ln in reversed(lines[:i]) if ln.strip()), "")
        if above.endswith("*/") or above.startswith("//"):
            continue
        end = i  # the declaration runs to the next line that starts at the margin with a closer
        if not re.search(r"[;})\]]\s*$", line) or line.rstrip().endswith(("{", "(", "=>", "[")):
            end = next((j for j in range(i + 1, len(lines)) if re.match(r"^[)}\]]", lines[j])),
                       min(i + 60, len(lines) - 1))  # fmt: skip
        kind = "type" if found.group("type") else "def"
        if kind == "type" and end - i < 3:
            continue  # a one-line type says what it is
        out.append((name, i + 1, end + 1, kind))
    return out


def targets(name: str, text: str):
    try:
        return python_targets(text) if name.endswith(".py") else script_targets(text)
    except SyntaxError:
        return []


def main() -> int:
    if len(sys.argv) < 2 or sys.argv[1] not in ("count", "show"):
        print(__doc__)
        return 2
    args = sys.argv[2:]
    limit = 40
    if "--max" in args:
        limit = int(args[args.index("--max") + 1])
        args = [a for a in args if a not in ("--max", str(limit))]
    names = [f for f in files(args) if f.endswith((".py", *SCRIPT_EXT))]
    per_folder: collections.Counter = collections.Counter()
    for name in names:
        text = Path(name).read_text(encoding="utf-8")
        found = targets(name, text)
        if not found:
            continue
        per_folder[name.rsplit("/", 1)[0] if "/" in name else "."] += len(found)
        if sys.argv[1] == "count":
            continue
        lines = text.split("\n")
        opening = next((ln.strip(' "*/') for ln in lines[:6] if ln.strip(' "*/#!')), "")
        print(f"\n## {name}  [{opening[:110]}]")
        for qualified, first, last, kind in found:
            body = lines[first - 1 : last]
            shown = body[:limit]
            print(f"@ {qualified}  ({kind}, lines {first}-{last})")
            print("\n".join(f"    {ln}"[:170] for ln in shown))
            if len(body) > limit:
                print(f"    ... ({len(body) - limit} more lines)")
    if sys.argv[1] == "count":
        for folder, count in sorted(per_folder.items()):
            print(f"{count:5d}  {folder}")
        print(f"{sum(per_folder.values()):5d}  in all, {len(names)} files looked at")
    return 0


if __name__ == "__main__":
    sys.exit(main())
