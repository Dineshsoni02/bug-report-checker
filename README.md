# Bug report checker

Maintainers of open-source projects have to reproduce a bug report before they can act on it. This tool does that step. Give it a GitHub issue, and it writes a small script that fails if the reported bug is there. It runs the script in a sandbox, on the release the report is about and on the latest one, and shows you the result.

It only reads from GitHub.

## Example

`bugcheck PrefectHQ/fastmcp 7851` took 22 seconds and answered:

> **Confirmed on 4.2.11.** Tools returning map or zip iterators should return the expected list of items just like generators do, but currently they return an empty result.
>
> | Version | Result |
> |---|---|
> | 4.2.11 | `AssertionError: Expected [1, 2] for with_map, got []` |

The script follows, as a starting point for a regression test. With [this fix](https://github.com/PrefectHQ/fastmcp/pull/7904) for the bug, it passes.

## Try it

You need Python 3.11 or newer, Docker, and a [Gemini API key](https://aistudio.google.com/api-keys). The free tier is enough: a report takes about 3 of its 500 requests a day.

In a virtual environment:

```
pip install -e .
bugcheck PrefectHQ/fastmcp 7851
```

Put the key in the environment variable `AUTODOC_API_KEY`, or change that name in `bugcheck.toml`. The same file says which model to use and how to install each project. Any service with an OpenAI-style API works.

With `--no-ai`, it only runs the report's own example and sends nothing to a model.

## How it works

1. **Install.** It installs the release that the report names, or else the newest one on the day of the report, with the dependencies that existed on that day.
2. **Run the example** from the report, if there is one.
3. **Write a check.** The model gets the report and what the example did, and turns them into a script with an `assert` for the right behavior. If the script crashes or misses the bug, the model sees the output and corrects it. It gets six tries.
4. **Look again.** If the `assert` fails, the model is asked in a new conversation whether this is really what the report describes, or whether something else went wrong, such as a server that wasn't ready. This second look can reject a check, but it can't confirm a bug.
5. **Compare.** The final script also runs on the latest release.

The model's word is never enough to confirm a bug. Every script runs twice, and its own `assert` has to fail both times.

## Results

The test uses 20 FastMCP bugs that were reported in December 2026 and have been fixed since. [A script](eval/select_cases.py) picked them by a fixed rule. The instructions for the model were tuned on 20 older bugs, and the model itself dates from July 2026, so it can't have learned about any of the 20 in its training.

| | Without AI | With AI, run 1 | With AI, run 2 |
|---|---|---|---|
| **Proven:** the script fails on the release with the bug and passes on the one with the fix | 4 of 20 | 14 of 20 | 15 of 20 |
| **Too strict:** the script shows the bug, but still fails after the fix | 0 | 3 | 1 |
| **Missed** | 16 | 3 | 3 |
| **Not finished** | 0 | 0 | 1 |
| **False alarms** on the release with the fix | 0 of 20 | 0 of 20 | 0 of 17 |

- Without AI, the tool can only run the report's own example, and most examples print something instead of checking it.
- The scripts that are too strict are the weak point. One insists on the words "validation error", while the fixed release says "Missing required argument(s)".
- Run 2 reached the free tier's limit of 500 requests a day with 4 of its 40 checks left.
- Twenty bugs from one project are a small sample. All of these reports include a Python example. Reports without one haven't been measured and are probably harder.

Every verdict and script is in `eval/results`. To repeat the test:

```
python eval/run_baseline.py cases.json
python eval/run_ai.py cases.json 1
```

## The sandbox

The code comes from strangers or from a model that read their report. So it runs without internet access, as an unprivileged user, on a read-only disk, and with none of this computer's files, settings or keys. It gets one CPU, 512 MB of memory and 60 seconds. Installing has internet access but uses ready-made packages only, so it doesn't run their code. `tests/test_sandbox.py` tries to get around these limits.

A container is not a perfect barrier: it wouldn't stop an attack on the Linux kernel that it shares with other containers.

## Limits

- It handles Python packages on PyPI. So far it has only been measured on FastMCP, and only been run on Windows.
- **Read a check before you rely on it.** It can test the wrong thing, and a report could try to trick the model into writing a check that always fails.
- On Gemini's free tier, Google may use what you send to improve its products. Use a paid key or `--no-ai` for reports that aren't public.

Downloaded packages stay in a Docker volume. `docker volume rm bugcheck-data` removes them.
