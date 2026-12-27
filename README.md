# Bug report checker

[![CI](https://github.com/Dineshsoni02/bug-report-checker/actions/workflows/ci.yml/badge.svg)](https://github.com/Dineshsoni02/bug-report-checker/actions/workflows/ci.yml)

Maintainers of open-source projects have to reproduce a bug report before they can act on it. This tool does that step. Give it a GitHub issue, and it writes a small script that fails if the reported bug is there. It runs the script in a sandbox, on the release the report is about and on the latest one, and shows you the result.

It only reads from GitHub.

## Example

`bugcheck PrefectHQ/fastmcp 7851` took 12 seconds, with the packages already downloaded, and answered:

> **Confirmed on 4.2.11.** Tools returning iterators like map() or zip() should return the expected values instead of an empty result.
>
> | Version | Result |
> |---|---|
> | 4.2.11 | `AssertionError: Expected [1, 2] for map, got []` |

The script follows, as a starting point for a regression test. With [this fix](https://github.com/PrefectHQ/fastmcp/pull/7904) for the bug, it passes.

## Try it

You need Python 3.11 or newer, Docker, and a key for at least one of the models below. Gemini's free tier is enough: a report takes about 3 requests, and Gemini 3.5 Flash-Lite allows 500 a day.

In a virtual environment:

```
pip install -e .
bugcheck PrefectHQ/fastmcp 7851
```

With `--no-ai`, it only runs the report's own example and sends nothing to a model.

### Models

The tool asks these models in order and skips those without a key. If one fails or reaches its limit, the next one takes over in the middle of the conversation. The report says which models answered and which failed.

| Model | Key goes in | Cost |
|---|---|---|
| Gemini 3.5 Flash-Lite, then 3.1 Flash-Lite | `BUGCHECK_GEMINI_KEY` ([get one](https://aistudio.google.com/api-keys)) | free, with a daily limit for each |
| Grok 4.7 | `BUGCHECK_GROK_KEY` ([get one](https://console.x.ai/team/default/api-keys)) | paid |
| Claude Opus 5.6 | `BUGCHECK_CLAUDE_KEY` ([get one](https://platform.claude.com/keys/api-keys)), after `pip install -e ".[claude]"` | paid |

`bugcheck.toml` holds this list, and how to install each project. You can change the order, the models and the names of the variables there, and add any other service with an OpenAI-style chat API that can answer in a JSON schema.

## How it works

1. **Install.** It installs the release that the report names, or else the newest one on the day of the report, with the dependencies that existed on that day.
2. **Run the example** from the report, if there is one.
3. **Write a check.** The model gets the report and what the example did, and turns them into a script with an `assert` for the right behavior. If the script crashes or misses the bug, the model sees the output and corrects it. It gets six tries.
4. **Look again.** If the `assert` fails, the model is asked in a new conversation whether this is really what the report describes, or whether something else went wrong, such as a server that wasn't ready. This second look can reject a check, but it can't confirm a bug.
5. **Compare.** The final script also runs on the latest release.

The model's word is never enough to confirm a bug. Every script runs twice, and its own `assert` has to fail both times.

## Results

The test uses 20 FastMCP bugs that were reported in December 2026 and have been fixed since. [A script](eval/select_cases.py) picked them by a fixed rule. The instructions for the models were tuned on 20 older bugs, and never with Gemini 3.1. The two models date from July and May 2026, so they can't have learned about any of the 20 in their training.

| | Without AI | Gemini 3.5 Flash-Lite, run 1 | Gemini 3.5 Flash-Lite, run 2 | Gemini 3.1 Flash-Lite |
|---|---|---|---|---|
| **Proven:** the script fails on the release with the bug and passes on the one with the fix | 4 of 20 | 14 of 20 | 15 of 20 | 14 of 20 |
| **Too strict:** the script shows the bug, but still fails after the fix | 0 | 3 | 1 | 2 |
| **Missed** | 16 | 3 | 4 | 4 |
| **False alarms** on the release with the fix | 0 of 20 | 0 of 20 | 0 of 20 | 0 of 20 |

- Each run asks one model only, without the others as a fallback. Grok and Claude haven't been measured.
- Without AI, the tool can only run the report's own example, and most examples print something instead of checking it.
- The models don't always fail on the same bugs: 12 of the 20 were proven in all three runs, and 17 in at least one.
- The scripts that are too strict are the weak point. One insists on the words "validation error", while the fixed release says "Missing required argument(s)".
- Run 2 reached the free tier's limit of 500 requests a day with 4 of its 40 checks left, and was finished the next day. Some of the other checks were asked again then, because their scripts print things like the time. That changed none of the counts.
- Twenty bugs from one project are a small sample. All of these reports include a Python example. Reports without one haven't been measured and are probably harder.

Every verdict and script is in `eval/results`. To repeat the test:

```
python eval/run_baseline.py cases.json
python eval/run_ai.py cases.json 1
python eval/run_ai.py cases.json 1 --model gemini-3.1-flash-lite
```

## The sandbox

The code comes from strangers or from a model that read their report. So it runs without internet access, as an unprivileged user, on a read-only disk, and with none of this computer's files, settings or keys. It gets one CPU, 512 MB of memory and 60 seconds. Installing has internet access but uses ready-made packages only, so it doesn't run their code. `tests/test_sandbox.py` tries to get around these limits.

A container is not a perfect barrier: it wouldn't stop an attack on the Linux kernel that it shares with other containers.

## Limits

- It handles Python packages on PyPI. So far it has only been measured on FastMCP and used on Windows. Its tests also pass on Linux.
- **Read a check before you rely on it.** It can test the wrong thing, and a report could try to trick the model into writing a check that always fails.
- The report goes to every model that is asked. On Gemini's free tier, Google may use it to improve its products. For reports that aren't public, use only services you trust with them, or `--no-ai`.

Downloaded packages stay in a Docker volume. `docker volume rm bugcheck-data` removes them.
