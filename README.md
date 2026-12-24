# code-context-comments

A skill for [Claude Code](https://claude.com/claude-code) that adds context comments to a
codebase, so you can open any file and understand what it does and where it sits in the whole
without opening anything else first.

It tells Claude to write three things:

1. **A file header**: one plain sentence on what the file does, its place in the architecture,
   and a `RELATED FILES` list of the files you would need next, each with the reason.
2. **Function and class descriptions**: what it does, side effects, errors, who calls it.
3. **Key-line comments**: only on lines that would be hard to trace if changed carelessly (a
   workaround, a business rule, a boundary, a hidden coupling), saying why, never what.

It also comes with a script that proves a commenting pass changed comments and nothing else.

## What a header looks like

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

## Install

Copy this folder into a skills folder Claude Code reads:

```bash
# for one project
git clone https://github.com/emosaku/code-context-comments .claude/skills/code-context-comments

# or for every project on your machine
git clone https://github.com/emosaku/code-context-comments ~/.claude/skills/code-context-comments
```

Then ask Claude to "add context comments to `src/ingest/`", or just write code: the skill also
applies to every file Claude creates or edits.

## The checker

"Comments never change behavior" is easy to say and easy to get wrong, so the skill does not
take it on trust. Run from inside your repo:

```bash
python3 scripts/check_comments.py changed          # working tree vs HEAD
python3 scripts/check_comments.py changed main     # a branch vs main
python3 scripts/check_comments.py related          # every RELATED FILES path exists
```

`changed` compares each changed file with its earlier version:

| Files | How it is checked |
|---|---|
| Python | The syntax trees must match once docstrings are removed. Docstrings the program reads at run time are reported separately as `BEHAVIOR`. |
| TypeScript, JavaScript | Both versions are compiled with comments removed (using your project's own `typescript` package) and must match. |
| Shell, SQL, YAML, TOML, Makefile, Dockerfile, CSS | Every changed line must be a whole-line comment or blank. |

`related` reads every `RELATED FILES` list and names each path that no longer exists, which is
how headers go stale after a rename.

It needs Python 3.10 or later and git; the TypeScript check also needs Node and a
`node_modules/typescript` somewhere above the file. It only reads; it never edits a file.

## Commenting a whole repo

Three more scripts do the mechanical part of a large pass. They were used to comment a
1,500-file Python and TypeScript repo, with the checker passing on every file.

| Script | What it does |
|---|---|
| `related_lists.py` | Works out each file's `RELATED FILES` list from facts it can check (imports, importers, tests, the scripts that run a file, the docs that name it) and writes it into the existing header. It writes no list where it finds no relationship. |
| `digest.py` | Prints only the functions, classes and types that still have no description, with their code, so the reader reads those and not whole files. |
| `annotate.py` | Takes the descriptions written after reading the digest and puts them in place, in the right comment form for the language. It compares each file with its original and refuses any file whose code would differ. |

```bash
python3 scripts/related_lists.py apply            # add the lists
python3 scripts/digest.py show src/ > chunk.txt   # what still needs a description
python3 scripts/annotate.py spec.txt              # place the written descriptions
python3 scripts/check_comments.py changed         # prove only comments changed
```

A spec for `annotate.py` is plain text:

```
## src/ingest/espn.py
@ fetch_page
Fetches one page of league data; raises on a non-200 answer.
```

The settings at the top of each script (line width, source folders, the paths to skip, where
the web code and the API live) are defaults from the repo they were written for. Set them to
your project before the first run.

## Where a "comment" is really behavior

The part of the skill most worth reading even if you never install it
([SKILL.md, section 5](SKILL.md#5-where-a-comment-is-behavior)). A few examples:

- A Python script that passes `__doc__` to its argument parser prints the file's docstring as
  `--help`, so a label on the first line shows up in the help text.
- FastAPI publishes a route's docstring in the OpenAPI schema, so editing one changes the schema
  file and any types generated from it.
- A Makefile's `## text` is often the `make help` output.
- A test that scans source files for a banned pattern can fail on a comment that quotes it.

## Limits

- For shell, SQL, YAML and the other line-checked kinds, a comment added at the end of a code
  line is reported for you to look at, not passed.
- The `BEHAVIOR` report uses simple signs (the file mentions `__doc__`; a function has a
  `router.get`-style decorator; a class has a base class). It can miss other ways a program reads
  docstrings, and it can flag a class whose docstring nothing reads.

## License

MIT. See [LICENSE](LICENSE).
