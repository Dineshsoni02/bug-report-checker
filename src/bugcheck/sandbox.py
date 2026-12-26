"""Runs code from bug reports inside locked-down Docker containers.

Installing and running are separate steps with opposite permissions:

- Installing has network access but never executes package code (wheels only).
- Running executes the untrusted script, without network access or a writable
  disk, as an unprivileged user.
"""

from __future__ import annotations

import contextlib
import hashlib
import re
import subprocess
import threading
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime

# Pinned so that a result can be repeated later with the same Python and uv.
IMAGE = (
    "ghcr.io/astral-sh/uv@sha256:"
    "e5b65587bce7de595f299855d7385fe7fca39b8a74baa261ba1b7147afa78e58"
)
VOLUME = "bugcheck-data"
LABEL = "bugcheck"
OUTPUT_LIMIT = 20_000
SCRIPT_PATH = "/tmp/script.py"

# A package name, optional extras and an optional exact version. Nothing else is
# accepted, so a requirement can't be an option, a URL or a shell command.
_REQUIREMENT = re.compile(
    r"[A-Za-z0-9][\w.-]*(\[[\w.,-]+\])?(==\d[\w.+!-]*)?", re.ASCII
)

# The lock lets several checks ask for the same environment at once.
_INSTALL = """
set -e
mkdir -p /data/envs
exec 9> "$ENV_PATH.lock"
flock 9
test -f "$ENV_PATH/.ready" && exit 0
rm -rf "$ENV_PATH"
uv venv -q "$ENV_PATH"
uv pip install -q --python "$ENV_PATH/bin/python" --compile-bytecode \
    --only-binary :all: --exclude-newer "$AS_OF" $REQUIREMENTS
touch "$ENV_PATH/.ready"
"""

# The script arrives on stdin, so no folder of this computer is ever mounted.
# Only the end of the output is kept, because that is where a traceback is.
_RUN = """
export PATH="$ENV_PATH/bin:$PATH"
cd /tmp
cat > script.py
started=$(date +%s)
timeout -k 2 "$TIME_LIMIT" python /tmp/script.py \
    < /dev/null > stdout.txt 2> stderr.txt
code=$?
tail -c "$OUTPUT_LIMIT" stdout.txt
tail -c "$OUTPUT_LIMIT" stderr.txt >&2
printf '\n[bugcheck seconds] %s' $(($(date +%s) - started)) >&2
exit $code
"""
_SECONDS = "\n[bugcheck seconds] "


class SandboxError(Exception):
    """The sandbox itself failed, so the run says nothing about the bug."""


@dataclass(frozen=True)
class Run:
    exit_code: int
    stdout: str
    stderr: str
    seconds: int
    timed_out: bool = False


class Sandbox:
    """Safe to share between threads. Never runs more than `max_containers`."""

    def __init__(self, time_limit: int = 60, max_containers: int = 8) -> None:
        self.time_limit = time_limit
        self._slots = threading.BoundedSemaphore(max_containers)

    def install(self, requirements: Sequence[str], as_of: datetime) -> str:
        """Install requirements as they would have resolved on a date.

        Returns the path of the environment. Dependencies released after the
        date are ignored, so an old bug is tested with the packages people had.
        """
        for requirement in requirements:
            if not _REQUIREMENT.fullmatch(requirement):
                raise ValueError(f"Not a plain requirement: {requirement!r}")
        wanted = " ".join(requirements)
        date = as_of.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
        recipe = f"{IMAGE}|{_INSTALL}|{wanted}|{date}"
        key = hashlib.sha256(recipe.encode()).hexdigest()[:16]
        path = f"/data/envs/{key}"
        result = self._docker(
            ["--memory", "2g", "--cpus", "2", "--pids-limit", "256"]
            + ["--volume", f"{VOLUME}:/data"]
            + _env(
                UV_CACHE_DIR="/data/cache",
                ENV_PATH=path,
                REQUIREMENTS=wanted,
                AS_OF=date,
            ),
            _INSTALL,
            time_limit=300,
        )
        if result.returncode != 0:
            raise SandboxError(
                f"Could not install {wanted} as of {date}: "
                f"{_text(result.stderr).strip()[-600:]}"
            )
        return path

    def run(self, env_path: str, script: str) -> Run:
        """Run an untrusted script in an installed environment."""
        result = self._docker(
            ["--network", "none", "--user", "1000:1000", "--read-only"]
            + ["--tmpfs", "/tmp:rw,noexec,nosuid,nodev,size=64m,mode=1777"]
            + ["--memory", "512m", "--memory-swap", "512m"]
            + ["--cpus", "1", "--pids-limit", "128"]
            + ["--volume", f"{VOLUME}:/data:ro"]
            + _env(
                ENV_PATH=env_path,
                TIME_LIMIT=str(self.time_limit),
                OUTPUT_LIMIT=str(OUTPUT_LIMIT),
                HOME="/tmp",
                PYTHONDONTWRITEBYTECODE="1",
                PYTHONHASHSEED="0",
                NO_COLOR="1",
                COLUMNS="200",
            ),
            _RUN,
            stdin=script.encode(),
            time_limit=self.time_limit + 30,
        )
        if result.returncode == 125:
            raise SandboxError(f"Docker failed: {_text(result.stderr).strip()[-600:]}")
        stderr, _, ending = _text(result.stderr).rpartition(_SECONDS)
        seconds = int(ending or 0)
        if seconds > self.time_limit + 10:
            # The clock jumped, so the computer slept in the middle of the run.
            return self.run(env_path, script)
        # `timeout` reports 124, or 137 if the script ignored the first signal.
        # Running out of memory also gives 137, but before the time limit.
        timed_out = result.returncode == 124 or (
            result.returncode == 137 and seconds >= self.time_limit
        )
        return Run(
            exit_code=result.returncode,
            stdout=_text(result.stdout),
            stderr=stderr,
            seconds=seconds,
            timed_out=timed_out,
        )

    def _docker(
        self, options: list[str], shell: str, *, time_limit: int, stdin: bytes = b""
    ) -> subprocess.CompletedProcess[bytes]:
        name = f"bugcheck-{uuid.uuid4().hex[:12]}"
        command = ["docker", "run", "--rm", "--interactive", "--name", name]
        command += ["--label", LABEL, "--log-driver", "none"]
        command += ["--cap-drop", "ALL", "--security-opt", "no-new-privileges"]
        command += [*options, IMAGE, "sh", "-c", shell]
        try:
            with self._slots:
                return subprocess.run(
                    command,
                    input=stdin,
                    capture_output=True,
                    timeout=time_limit,
                    check=False,
                )
        except FileNotFoundError as error:
            raise SandboxError("Docker is not installed or not on PATH") from error
        except subprocess.TimeoutExpired as error:
            with contextlib.suppress(subprocess.TimeoutExpired):
                subprocess.run(
                    ["docker", "kill", name],
                    capture_output=True,
                    timeout=20,
                    check=False,
                )
            raise SandboxError(
                f"The container did not stop in {time_limit}s"
            ) from error


def _env(**variables: str) -> list[str]:
    return [part for k, v in variables.items() for part in ("--env", f"{k}={v}")]


def _text(output: bytes) -> str:
    return output.decode("utf-8", errors="replace").replace("\r\n", "\n")
