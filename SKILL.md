---
name: code-context-comments
description: Add or update context comments so any file can be understood on its own - a file header (what it does, where it sits, which files to open next), function and class descriptions, and comments on the lines that matter. Use when asked to comment, document, annotate or "add context" to a file, folder or repo, and apply it to every file you create or edit while writing code.
---

# Code context comments

Goal: anyone can open any file in the project and understand what it does and where it sits in
the whole, without opening anything else first.

Apply this in two situations:

- **Commenting existing code when asked** (one file, a folder, or the whole repo).
- **Writing or editing code**: every new file gets the header and comments as it is written, and
  every edited file has its header and comments brought up to date in the same change.

Comments must never change behavior. Do not refactor, rename, reorder, or reformat code while
commenting. Section 5 lists the places where a "comment" is in fact behavior, and section 7 is
how to prove nothing else changed.

## 1. File header

Put a header comment at the top of every source file, in the language's own comment or docstring
style. It goes after anything that must come first (shebang, encoding line, license block,
package declaration, directives such as `"use client"` or `#pragma once`).

The header has two parts, in this order.

### Summary and purpose

The **first line is one plain sentence saying what the file does**, with no label in front of it
and on the same line as the opening quotes in Python. Tools read that line: editor hover text,
documentation generators, and command-line scripts that print it as their `--help`.

Then, in the same paragraph or the next, two to five sentences in all covering:

- What the file does.
- Its place in the architecture: which layer or stage it belongs to (for example ingestion,
  transformation, API route, UI component, config, test), what calls or triggers it, and what it
  hands off to.
- Why it exists as its own file, when that is not obvious.

A script someone runs by hand also keeps its usage lines (the commands to type) in the header.

### Related files

A list under the label `RELATED FILES`: the files someone would need next, each with a path
from the repo root and a reason. Usually three to eight entries. Look beyond the file's own
directory. Candidates:

- Files it imports from or calls, when they hold logic the reader needs (skip standard library
  and third-party packages).
- Files that call or import this one.
- Config, environment, or schema files that control its behavior or define the data it reads and
  writes.
- Files that must change together with it (a matching migration, a mirrored type definition, a
  paired frontend and backend handler, a generated file that must be regenerated).
- Its tests.
- The project doc that explains the feature, when there is one.

The reason says how the two relate, not what the other file is in general. "Defines the Trade
schema this file validates against" is useful. "Contains models" is not.

Rules that keep the list true and short:

- **One entry per line, starting `- path:`**, the path written out in full from the repo root.
  The checker in section 7 reads exactly this shape.
- **A file used everywhere names the group, not each user.** For a shared module with dozens of
  callers write `- api/routes/*.py: every route reads league data through this` and then name
  the one or two callers that best show how it is used.
- **Prefer what the reader could not find alone.** An import is one click away in an editor. The
  config file that changes this file's behavior, the job that triggers it, and the file that
  breaks when its output changes are not.
- **Tests list what they test.** A test file's first related entry is the file under test.

### Verify before writing the header

Read the file, then check the relationships instead of guessing:

- Read its imports.
- Search the repo for where its module name, functions, and classes are used.
- Look for config keys, table names, routes, and env vars it references, and find where they are
  defined.
- Look for a matching test file.

If the wider architecture cannot be determined from the repo, describe what is verifiable and
leave the rest out. Never invent a caller, a layer, or a relationship.

### Example (Python)

```python
"""Loads raw league data from the ESPN API and writes it to the staging tables.

This is the first stage of the pipeline: the scheduler in jobs/nightly.py
calls run() once a day, and transform/standings.py reads what this writes.

RELATED FILES
- jobs/nightly.py: schedules and calls run(); the retry policy lives there.
- transform/standings.py: consumes the staging tables written here, so a
  column change in this file breaks it.
- config/espn.yaml: league ID and season; read at import time.
- db/schema/staging.sql: defines the tables this file inserts into.
- tests/test_ingest.py: covers the pagination and empty-response cases.
"""
```

### Example (TypeScript / TSX)

```tsx
/**
 * The trade finder page: lists win-win trades for the signed-in manager's team.
 *
 * A route component (web/src/App.tsx mounts it at /leagues/:leagueId/trades). It only draws:
 * the search itself runs on the server.
 *
 * RELATED FILES
 * - api/routes/trades.py: the /trade-finder endpoint this page calls.
 * - web/src/api/schema.d.ts: generated types for that endpoint's response; never edit by hand.
 * - web/src/pages/trades/TradeContext.tsx: the settings (window, delta) every request sends.
 * - web/src/pages/trades/trades.test.tsx: covers the empty list and the lopsided-trade toggle.
 */
```

Use the same shape in every language, with that language's comment syntax (`#` lines in shell,
YAML and Makefiles; `--` lines in SQL).

## 2. A file that already has a header

In a mature repo this is the usual case, so decide it before starting: most files already open
with a paragraph someone wrote on purpose. That text often holds what cannot be worked out again
from the code: why it was built this way, the date something broke, the decision behind a rule.

- **Keep the existing text.** Do not rewrite it into new words for the sake of the format.
- **Add only what is missing**: a first sentence that states what the file does (if the header
  opens with history or a ticket code), the place in the architecture, and the `RELATED FILES`
  list. Paths already named in the prose move into the list with their reasons; do not say them
  twice.
- **Fix what is wrong**: a path that no longer exists, a caller that was removed, a description
  of behavior the code no longer has.
- Never leave two headers.

A header that already answers "what, where, what next" and only lacks the label gets the list and
nothing else. A small diff is a feature: it is easier to check and collides with less work in
progress.

## 3. Function and class descriptions

Functions, methods, and classes get a description in the language's standard form (docstring,
JSDoc, doc comment). Cover:

- What it does and why it exists, in one or two sentences.
- Parameters and return value when the names and types do not already make them clear.
- Side effects: writes, network calls, mutation of inputs or shared state.
- Errors it raises or deliberately swallows.
- Who calls it, when that is not obvious from the file.

Trivial functions (simple getters, one-line wrappers) get a single line. Do not pad.

No description needed when it would only repeat the name:

- A test whose name already states the case (`test_empty_page_stops_the_loop`). Describe a test
  only when the reason for it is not in the name: the bug it pins, the odd fixture it needs.
- A small private helper or inner function used once, right next to its caller.
- A UI component's props type when each prop's name and type say it all.

## 4. Key-line comments

Most lines get no comment. Comment a line or block only when it meets at least one of these
tests:

- **Non-obvious reason**: a workaround, a business rule, a magic number or threshold, a choice
  that looks wrong but is deliberate.
- **Side effect**: it writes to a database, file, or network, or mutates state that other code
  depends on.
- **Boundary**: data enters or leaves the system here, or changes shape (a query, an API call, a
  parse, a join, a type conversion).
- **Control-flow pivot**: an early return, a retry, a caught and ignored error, or a branch that
  changes the outcome.
- **Trap**: order dependence, time zones, null or empty handling, off-by-one risk, concurrency,
  or a line that is expensive to run.
- **Assumption**: something the code relies on that is not checked here.
- **Hidden coupling**: it must stay in sync with something in another file. Name that file.

A useful check: if this line were deleted or changed carelessly, would something break in a way
that is hard to trace? If yes, comment it.

Key-line comments explain why or what to watch for. They never restate what the code literally
does. Write `# ESPN returns at most 50 rows per page, so loop until a short page`, not
`# loop through pages`.

In a long function, a short comment above each logical block ("validate input", "build the
query", "write results") is fine as signposting.

**Only state a reason you can point to.** The reason for a magic number or a workaround comes
from the code around it, a test, the git history (`git log -S'<the value>' -- <file>`), or a
project doc. If none of them says why, write what the line protects against only if that is
plain from the code, and otherwise leave it uncommented and put it in the final report. A
made-up reason is worse than none: the next reader will trust it.

**Write for a reader who has no ticket list open.** A bare code such as `PAY-142` or `CAP7`
explains nothing to someone reading the file alone. Keep existing codes (they are how to search
the backlog and git history), but say in plain words what the item was the first time one appears
in a file: `# CAP7 (salary caps): a trade may not push either team over the cap`. Never add a
new comment that is only a code.

### Existing comments

- Keep comments that are accurate, including dates and the story of what went wrong.
- Fix or remove comments that are stale or wrong.
- Leave `TODO`, `FIXME`, license text, and linter or type-checker directives (`# noqa`,
  `# fmt: skip`, `# type: ignore`, `// eslint-disable`, `// @ts-expect-error`) exactly where
  they are: they act on the line they sit on, so a comment inserted between a directive and its
  line can switch it off.

## 5. Where a comment is behavior

"Comments never change behavior" is false in these places. Find out which ones the project has
before the first edit (search for `__doc__`, check how the web framework builds its API schema,
look for tests that read source files as text).

- **Python docstrings are data the program can read.** They are not thrown away like `#`
  comments.
  - A script that passes `__doc__` to its argument parser prints the module docstring as its
    `--help`. Keep the first paragraph a clean summary (this is why the header has no label in
    front of its first sentence).
  - Web frameworks such as FastAPI publish a route function's docstring, and a data model's, in
    the API schema. Editing one changes the schema file and anything generated from it. Either
    regenerate those files in the same change, or put the new explanation in `#` comments above
    the function and leave the docstring alone.
- **Help text made from comments.** A Makefile target's `## text` is often what `make help`
  prints. Treat it as output, not as a comment.
- **Tests and checks that read source as text.** Some projects scan their own code for banned
  words or patterns, and a comment that quotes the banned pattern as an example can fail the
  check. Run the whole test suite, not only the tests for the files touched.
- **Templates and embedded text.** A `#` or `--` line inside a heredoc, a multi-line string, or a
  SQL file that is filled in with placeholders (`{project}`) is content, not a comment. Do not
  add comment lines inside those, and do not write placeholder braces in a SQL comment.
- **JSX.** Inside markup a comment is `{/* text */}`; `//` there is printed on the page.
- **Line continuations.** In shell and Makefiles a comment cannot sit inside a command that
  continues with `\`. Put it above the command.
- **Formatters and line limits.** Comments count toward the line-length limit. Wrap them to the
  project's limit and run the formatter on the files you changed only, never on a whole folder.

## 6. Files to skip

- Formats with no comment syntax (JSON, for example).
- Generated code, lock files, minified files, vendored or third-party code, build output. To
  tell whether a file is generated, look for a "generated" notice at its top and for a build
  command that writes it (Makefile, `package.json` scripts, CI). Comment the generator instead.
- Data files, binary files, and notebooks.
- Empty files such as a bare `__init__.py`.
- Config files that do allow comments (YAML, TOML, `.env` examples) get a short header and
  comments on non-obvious settings only.

## 7. Prove nothing but comments changed

Tests passing does not prove this; a deleted line in an untested branch passes too. Run the
checker that ships with this skill, from inside the repo, before committing:

```bash
python3 <this skill's folder>/scripts/check_comments.py changed            # working tree vs HEAD
python3 <this skill's folder>/scripts/check_comments.py changed main       # a branch vs main
python3 <this skill's folder>/scripts/check_comments.py related            # every RELATED FILES path exists
```

- `changed` compares each changed file with its earlier version. Python: the code must be
  identical once docstrings are removed, and it lists separately (`BEHAVIOR`) every changed
  docstring the program reads at run time. TypeScript and JavaScript: both versions are compiled
  with comments removed and must match. Shell, SQL, YAML, TOML, Makefile, Dockerfile, CSS: every
  changed line must be a whole-line comment.
- `related` names every listed path that does not exist. Run it after any rename, move or delete
  as well, since that is when headers go stale.

Every `CHANGED` line must be undone. Every `BEHAVIOR` line must be either undone or matched by
regenerating what depends on it. A `NOT CHECKED` file needs its diff read by eye. Then run the
project's own linter and full test suite.

## 8. Keeping headers current

When an edit changes what a file does, what it depends on, or what depends on it, update its
header in the same change. When a new file becomes relevant to existing files, add it to their
`RELATED FILES` lists. When a file is renamed, moved, or deleted, search the repo for its old
path and fix every header that points to it, then run the `related` check.

## 9. Commenting a whole repo or folder

1. **Map the project first**: entry points, main layers, how data flows between them. Read the
   README, the agent rules file (`CLAUDE.md`), and the docs folder before reading code: the map
   may already be written. Use one map for every header so the descriptions agree with each
   other, and use the project's own names for its layers.
2. **Measure before planning.** Count how many files already have a header and how many
   functions already have a description. The work is usually "fill gaps and add the related
   list", not "write everything", and the count tells you how big each batch is.
3. **Work in batches by directory or layer**, one commit per batch, comments only. Never mix a
   commenting batch with a code change: it hides the code change inside a large diff.
4. **Mind work in progress.** A header edit touches the top of the file, where imports change
   most, so it conflicts with any open branch that edits the same file. Before a batch, check
   which files other branches or worktrees are changing and leave those for last, or comment
   them on their own branch. Follow the project's branching rule for the batch itself.
5. **Run section 7's checks after each batch**, not once at the end.
6. **Finish with a short report**: files commented, files skipped and why, anything whose role
   could not be verified, magic numbers and workarounds whose reason could not be found, and
   stale comments that were removed.

### Tools for a large repo

By hand this is weeks of reading. Three scripts in `scripts/` do the mechanical part and leave
the reading and the wording to you. Each one's header explains its settings (line width, source
folders, which paths to skip): set them to the project before the first run.

```bash
python3 <this skill's folder>/scripts/related_lists.py missing        # files with no header yet
python3 <this skill's folder>/scripts/related_lists.py apply          # add RELATED FILES lists
python3 <this skill's folder>/scripts/digest.py count                 # undescribed functions, per folder
python3 <this skill's folder>/scripts/digest.py show PATH.. > chunk.txt   # their code, to read
python3 <this skill's folder>/scripts/annotate.py spec.txt            # place the descriptions you wrote
```

- `related_lists.py` builds each list from facts it can check (imports, importers, tests, the
  scripts that run a file, the docs that name it) and writes none where it finds none.
- `digest.py` prints only the functions, classes and types that still lack a description, so
  you read those and not whole files. A long body is cut short: describe only what the shown
  code supports, and open the file when that is not enough.
- `annotate.py` takes a plain-text spec (`## path`, `@ name`, then the sentence) and writes each
  description in the right form for the language. It compares every file with its original
  first and refuses a file whose code would differ.

Then run section 7's checks as usual; the scripts do not replace them.

## Notes for this project

Keep a short section here (or in the project's agent rules file) with what you measured in your
own repo: how many files already have headers, which scripts read `__doc__`, which files are
generated, which tests read source as text, the lint and test commands, and where ticket codes
are explained. It saves working it out again on every run.
