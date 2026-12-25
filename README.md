# Bug report checker

Give it a GitHub issue. It runs the code from the report in a sandbox, on the
release the report is about and on the latest one, and says whether the bug is
real. It only reads from GitHub.

## Try it

Docker must be running.

```
py -m venv .venv
.venv\Scripts\python -m pip install -e .
.venv\Scripts\bugcheck PrefectHQ/fastmcp 7100
```

It answers:

> **Confirmed on 4.2.7.** It fails with the error in the report:
> `jsonschema.exceptions.SchemaError: True is not of type 'number'`
>
> It no longer fails on 4.2.11, the latest release.

## How it works

1. It finds the Python example in the report and the version the report names.
2. It installs that release with the dependencies that existed on the day of the
   report, so an old bug is tested as people had it.
3. It runs the example twice in a sandbox and ignores output that changes between
   the two runs, such as port numbers.
4. It does the same on the latest release, then says what it saw.

`bugcheck.toml` says how to install each project.

## Results so far

Tested on the 20 newest fixed bugs in FastMCP, reported from 6 to 21 December
2026. `eval/select_cases.py` picks them by rule, not by hand. Each example ran on
the release before the fix and on the one with it.

| What the report's own code does | Reports |
|---|---|
| Proves the bug: fails before the fix and not after | 4 |
| Shows the bug in what it prints, but doesn't check it | 9 |
| Runs, but shows no difference | 5 |
| Can't run in the sandbox | 2 |

- **No difference:** four only define a server, and the bug needs a further step
  such as a `fastmcp` command (#7240, #7246, #7274, #7290). One shows the bug
  only as two random IDs that should match (#7094).
- **Can't run:** one needs FastMCP's own test files (#7408), and one downloads
  packages (#7133).

There is no AI in this version. **4 of 20 is the score an AI step has to beat.**
Its job would be to turn a report into a script that fails if the bug is there,
without seeing the fix.

## The sandbox

The code comes from strangers, so it runs without network access, as an
unprivileged user, on a read-only disk, and with none of this computer's files or
settings. It gets one CPU, 512 MB of memory and 30 seconds. Installing has
network access but uses ready-made packages only, so it doesn't run their code.
`tests/test_sandbox.py` tries to get around these limits.

A container is not a perfect barrier: it wouldn't stop an attack on the Linux
kernel that it shares with other containers.

## Limits

- It only handles Python packages on PyPI.
- All 20 test cases are real bugs. How often it would confirm a bug that isn't
  real hasn't been measured.
- `fastapi` was added to the FastMCP settings after a first run showed that two
  of the reports need it.

Downloaded packages stay in a Docker volume. `docker volume rm bugcheck-data`
removes them.
