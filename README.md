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

The script follows, ready to become a regression test. [This fix](https://github.com/PrefectHQ/fastmcp/pull/7904) for the bug makes it pass.

## Try it

You need Python 3.11 or newer, Docker, and a [Gemini API key](https://aistudio.google.com/api-keys). The free tier is enough.

```
py -m venv .venv
.venv\Scripts\python -m pip install -e .
.venv\Scripts\bugcheck PrefectHQ/fastmcp 7851
```

`bugcheck.toml` names the environment variable that holds the key. It also says which model to use and how to install each project. Any service with an OpenAI-style API works.

With `--no-ai`, it only runs the report's own example and sends nothing to a model.

## How it works

1. **Install.** It installs the release that the report names, with the dependencies that existed on the day of the report.
2. **Run the example** from the report, if there is one.
3. **Write a check.** The model gets the report and what the example did, and turns them into a script with an `assert` for the right behavior. If the script crashes or misses the bug, the model sees the output and corrects it, up to six times.
4. **Look again.** If the `assert` fails, the model is asked in a new conversation whether this is really what the report describes, or whether something else went wrong, such as a server that wasn't ready. This second look can reject a check, but it can't confirm a bug.
5. **Compare.** The final script also runs on the latest release.

The model never decides whether a bug is there. A bug is only confirmed when a script that ran in the sandbox failed at its own `assert`, twice in a row.

## Results

RESULTS_GO_HERE

## The sandbox

The code comes from strangers or from a model that read their report. So it runs without internet access, as an unprivileged user, on a read-only disk, and with none of this computer's files, settings or keys. It gets one CPU, 512 MB of memory and 60 seconds. Installing has internet access but uses ready-made packages only, so it doesn't run their code. `tests/test_sandbox.py` tries to get around these limits.

A container is not a perfect barrier: it wouldn't stop an attack on the Linux kernel that it shares with other containers.

## Limits

- It handles Python packages on PyPI, and has only been measured on FastMCP.
- **Read a check before you rely on it.** It can test the wrong thing, and a report could try to trick the model into writing a check that always fails.
- On Gemini's free tier, Google may use what you send to improve its products. Use a paid key or `--no-ai` for reports that aren't public.

Downloaded packages stay in a Docker volume. `docker volume rm bugcheck-data` removes them.
