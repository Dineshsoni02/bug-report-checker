"""Tries to break out of the sandbox. These tests start real containers."""

import subprocess
from datetime import UTC, datetime

import pytest

from bugcheck.sandbox import OUTPUT_LIMIT, Sandbox

DAY = datetime(2023, 6, 1, tzinfo=UTC)


@pytest.fixture(scope="session")
def docker() -> None:
    try:
        subprocess.run(["docker", "info"], capture_output=True, check=True, timeout=20)
    except (OSError, subprocess.SubprocessError):
        pytest.skip("Docker isn't running")


@pytest.fixture(scope="session")
def env_path(docker: None) -> str:
    return Sandbox().install(["iniconfig"], DAY)


@pytest.mark.docker
def test_dependencies_are_the_ones_of_that_day(env_path: str):
    script = "from importlib.metadata import version; print(version('iniconfig'))"

    # 2.1.0 has been out since 2025.
    assert Sandbox().run(env_path, script).stdout == "2.0.0\n"


CONNECT = "import socket; socket.create_connection(({!r}, 443), 3)"
ATTACKS = {
    CONNECT.format("1.1.1.1"): "Network is unreachable",
    CONNECT.format("host.docker.internal"): "name resolution",
    CONNECT.format("pypi.org"): "name resolution",
    "open('/etc/evil', 'w')": "Read-only file system",
    "import iniconfig; open(iniconfig.__file__, 'a')": "Permission denied",
    "import os; os.setuid(0)": "Operation not permitted",
    "import os; os.listdir('/root')": "Permission denied",
    "import os; os.execv('/tmp/script.py', ['x'])": "Permission denied",
}


@pytest.mark.docker
@pytest.mark.parametrize(("attack", "reason"), ATTACKS.items())
def test_blocked(env_path: str, attack: str, reason: str):
    run = Sandbox().run(env_path, attack)

    assert run.exit_code == 1
    assert reason in run.stderr


@pytest.mark.docker
def test_secrets_of_this_computer_are_not_visible(env_path: str, monkeypatch):
    monkeypatch.setenv("GITHUB_TOKEN", "secret-value")
    script = "import os; print(dict(os.environ)); print(open('/proc/mounts').read())"

    run = Sandbox().run(env_path, script)

    assert run.exit_code == 0
    assert "secret-value" not in run.stdout
    assert "C:" not in run.stdout


@pytest.mark.docker
def test_endless_script_is_stopped(env_path: str):
    run = Sandbox(time_limit=2).run(env_path, "while True: pass")

    assert run.timed_out


def test_run_is_repeated_if_the_computer_slept(monkeypatch):
    results = iter(
        [
            subprocess.CompletedProcess([], 124, b"", b"\n[bugcheck seconds] 5000"),
            subprocess.CompletedProcess([], 0, b"done\n", b"\n[bugcheck seconds] 2"),
        ]
    )
    monkeypatch.setattr(Sandbox, "_docker", lambda *_, **__: next(results))

    run = Sandbox().run("/data/envs/any", "print('done')")

    assert (run.exit_code, run.stdout, run.timed_out) == (0, "done\n", False)


@pytest.mark.docker
def test_too_much_memory_is_not_mistaken_for_a_timeout(env_path: str):
    run = Sandbox().run(env_path, "x = bytearray(2_000_000_000); print(len(x))")

    assert run.exit_code != 0
    assert not run.timed_out


@pytest.mark.docker
def test_only_the_end_of_long_output_is_kept(env_path: str):
    run = Sandbox().run(env_path, "print('x' * 1_000_000); print('the end')")

    assert len(run.stdout) <= OUTPUT_LIMIT
    assert run.stdout.endswith("the end\n")


@pytest.mark.docker
def test_exit_code_and_traceback_are_kept(env_path: str):
    run = Sandbox().run(env_path, "print('before'); {}['id']")

    assert (run.exit_code, run.stdout) == (1, "before\n")
    assert run.stderr.rstrip().endswith("KeyError: 'id'")


@pytest.mark.parametrize(
    "requirement",
    [
        "--index-url=https://evil.example",
        "pkg @ https://evil.example/pkg.whl",
        "pkg; touch /tmp/x",
        "$(id)",
        "pkg==1.0 other",
        "../pkg",
        "",
    ],
)
def test_only_plain_requirements_are_installed(requirement: str):
    with pytest.raises(ValueError, match="Not a plain requirement"):
        Sandbox().install([requirement], DAY)
