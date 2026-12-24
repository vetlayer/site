"""The runner: a child process with a deadline, an output cap and a slot limit."""

import asyncio
import os
import sys
import time
from pathlib import Path

import pytest
from vetlayer.render import Report

from tests.servers import BikeServer
from vetlayer_site import runner
from vetlayer_site.guards import Target
from vetlayer_site.runner import RunError, RunSlots, child_environment, run_lint

HERE = Path(__file__).resolve().parent
FAKE = str(HERE / "fake_child.py")
LOOPBACK = str(HERE / "child_loopback.py")
TARGET = Target(url="https://a.example/mcp", host="a.example", port=443)
HEADER_MARKER = "marker-for-the-header-value-one"


def fake(mode, pidfile=None):
    return (sys.executable, "-I", FAKE, mode, *([str(pidfile)] if pidfile else []))


def run(coro):
    return asyncio.run(coro)


def refused(mode, status, **kwargs):
    with pytest.raises(RunError) as exc:
        run(run_lint(TARGET, None, command=fake(mode), **kwargs))
    assert exc.value.status == status
    return exc.value


def pids_of(pidfile):
    return [int(p) for p in Path(pidfile).read_text().split()]


def alive(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True  # a zombie also answers, so this proves the child was reaped


def wait_gone(pids, seconds=5.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if not any(alive(p) for p in pids):
            return True
        time.sleep(0.05)
    return False


# ---------------------------------------------------------------- failures first


@pytest.mark.parametrize(
    ("mode", "status"),
    [
        ("garbage", 502),
        ("crash", 502),
        ("abort", 502),
        ("empty", 502),
        ("deep", 502),
        ("bad-report", 502),
        ("extra-report-field", 502),
        ("no-report", 502),
        ("not-an-object", 502),
        ("ok-flag-string", 502),
        ("ok-then-crash", 502),
    ],
)
def test_a_bad_child_is_a_502_with_a_fixed_sentence(mode, status):
    err = refused(mode, status)
    assert err.sentence in {runner.CRASHED, runner.BAD_OUTPUT}
    assert err.__cause__ is None and err.__context__ is None


def test_output_past_the_cap_is_502_and_reading_stops(tmp_path):
    started = time.monotonic()
    err = refused("huge", 502, max_output=1000, timeout_s=20)
    assert err.sentence == runner.REPORT_TOO_LARGE
    assert time.monotonic() - started < 10  # it did not wait for the child's 30 s sleep


def test_endless_output_is_502_and_the_child_is_killed_and_reaped(tmp_path):
    pidfile = tmp_path / "pids"
    with pytest.raises(RunError) as exc:
        run(run_lint(TARGET, None, command=fake("endless", pidfile), max_output=100_000))
    assert (exc.value.status, exc.value.sentence) == (502, runner.REPORT_TOO_LARGE)
    assert wait_gone(pids_of(pidfile))


def test_a_hanging_child_is_504_and_killed_and_reaped(tmp_path):
    pidfile = tmp_path / "pids"
    started = time.monotonic()
    with pytest.raises(RunError) as exc:
        run(run_lint(TARGET, None, command=fake("hang", pidfile), timeout_s=1.0))
    assert (exc.value.status, exc.value.sentence) == (504, runner.TIMEOUT)
    assert time.monotonic() - started < 5
    assert wait_gone(pids_of(pidfile))


def test_the_whole_process_group_is_killed_grandchildren_too(tmp_path):
    pidfile = tmp_path / "pids"
    started = time.monotonic()
    with pytest.raises(RunError):
        run(run_lint(TARGET, None, command=fake("grandchild", pidfile), timeout_s=1.5))
    assert time.monotonic() - started < 8  # not held up by a grandchild holding the pipe open
    child, grandchild = pids_of(pidfile)
    assert wait_gone([child, grandchild])


def test_cancellation_kills_the_child(tmp_path):
    pidfile = tmp_path / "pids"

    async def scenario():
        task = asyncio.create_task(run_lint(TARGET, None, command=fake("hang", pidfile)))
        for _ in range(100):
            if pidfile.exists() and pidfile.read_text():
                break
            await asyncio.sleep(0.05)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    run(scenario())
    assert wait_gone(pids_of(pidfile))


def test_cancellation_kills_grandchildren_too(tmp_path):
    pidfile = tmp_path / "pids"

    async def scenario():
        task = asyncio.create_task(run_lint(TARGET, None, command=fake("grandchild", pidfile)))
        for _ in range(100):
            if pidfile.exists() and len(pidfile.read_text().split()) == 2:
                break
            await asyncio.sleep(0.05)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    started = time.monotonic()
    run(scenario())
    assert time.monotonic() - started < 15
    assert wait_gone(pids_of(pidfile))


def test_a_missing_command_is_a_502_not_an_exception():
    with pytest.raises(RunError) as exc:
        run(run_lint(TARGET, None, command=("/nonexistent/binary",)))
    assert exc.value.status == 502


def test_child_reported_refusal_is_400_with_its_sentence():
    err = refused("refused", 400)
    assert err.sentence == "That host does not have a public internet address."


def test_child_reported_failure_is_502_with_its_sentence():
    err = refused("failed", 502)
    assert err.sentence == "No answer from https://a.example within 8s."


@pytest.mark.parametrize("mode", ["bad-sentence", "error-not-string", "control-sentence"])
def test_child_sentences_that_are_not_clean_text_are_replaced(mode):
    err = refused(mode, 502)
    assert err.sentence == runner.CRASHED


# ---------------------------------------------------------------- how the child is started


def test_environment_is_built_from_nothing(monkeypatch):
    for name in ["HTTPS_PROXY", "http_proxy", "ALL_PROXY", "SECRET_TOKEN", "AWS_SECRET_ACCESS_KEY"]:
        monkeypatch.setenv(name, HEADER_MARKER)
    env = child_environment()
    assert set(env) == {"PATH", "LC_ALL"}
    assert HEADER_MARKER not in "".join(env.values())


def test_the_child_sees_only_that_environment(monkeypatch):
    monkeypatch.setenv("HTTPS_PROXY", HEADER_MARKER)
    monkeypatch.setenv("SECRET_TOKEN", HEADER_MARKER)
    err = refused("env", 502)
    names = err.sentence.split(" ", 1)[1].split(",")
    assert "HTTPS_PROXY" not in names and "SECRET_TOKEN" not in names
    assert set(names) <= {
        "PATH",
        "LC_ALL",
        "LC_CTYPE",
        "__CF_USER_TEXT_ENCODING",
        "PWD",
        "SHLVL",
        "_",
    }


def test_the_request_goes_on_stdin_never_argv(monkeypatch):
    seen = {}
    real = asyncio.create_subprocess_exec

    async def spy(*args, **kwargs):
        seen["args"], seen["kwargs"] = args, kwargs
        return await real(*args, **kwargs)

    monkeypatch.setattr(runner.asyncio, "create_subprocess_exec", spy)
    with pytest.raises(RunError) as exc:
        run(run_lint(TARGET, ("Authorization", HEADER_MARKER), command=fake("stdin")))
    assert HEADER_MARKER not in " ".join(seen["args"])
    assert HEADER_MARKER not in exc.value.sentence
    assert "keys ['header', 'host', 'port', 'url']" in exc.value.sentence
    assert seen["kwargs"]["stdin"] == asyncio.subprocess.PIPE
    assert seen["kwargs"]["stderr"] == asyncio.subprocess.DEVNULL
    assert seen["kwargs"]["start_new_session"] is True


def test_no_header_means_no_header_key():
    err = refused("stdin", 502)
    assert "keys ['host', 'port', 'url']" in err.sentence


def test_a_flood_on_stderr_does_not_block_the_child():
    report = run(run_lint(TARGET, None, command=fake("stderr-flood"), timeout_s=20))
    assert isinstance(report, Report)


def test_default_command_is_the_isolated_module():
    assert runner.DEFAULT_COMMAND == (sys.executable, "-I", "-m", "vetlayer_site.lint_child")


# ---------------------------------------------------------------- slots


def test_slots_refuse_straight_away_when_full():
    slots = RunSlots(2)
    assert slots.try_acquire() and slots.try_acquire()
    assert slots.try_acquire() is False
    assert slots.in_use == 2
    slots.release()
    assert slots.try_acquire() is True
    slots.release()
    slots.release()
    assert slots.in_use == 0


def test_releasing_a_slot_never_held_is_an_error():
    slots = RunSlots(1)
    with pytest.raises(RuntimeError):
        slots.release()


@pytest.mark.parametrize("n", [0, -1])
def test_at_least_one_slot(n):
    with pytest.raises(ValueError):
        RunSlots(n)


# ---------------------------------------------------------------- the happy path


def test_a_fake_ok_child_gives_a_validated_report():
    report = run(run_lint(TARGET, None, command=fake("ok")))
    assert isinstance(report, Report) and report.server == "bikeshop"


def test_a_real_run_against_a_loopback_bike_shop_with_a_header():
    with BikeServer() as server:
        target = Target(url=server.url, host="127.0.0.1", port=server.port)
        report = run(
            run_lint(
                target,
                ("Authorization", HEADER_MARKER),
                command=(sys.executable, "-I", LOOPBACK),
                timeout_s=30,
            )
        )
    assert report.summary.tools == 2 and report.summary.critical >= 1
    assert set(server.seen("authorization")) == {HEADER_MARKER}


def test_a_real_run_with_the_shipped_command_refuses_loopback():
    with BikeServer() as server:
        target = Target(url=server.url, host="127.0.0.1", port=server.port)
        with pytest.raises(RunError) as exc:
            run(run_lint(target, None, timeout_s=30))
    assert exc.value.status == 400
    assert server.requests == []


# ---------------------------------------------------------------- the group is killed only while it is ours


def test_the_success_path_does_not_signal_a_process_group_that_may_have_been_reused(monkeypatch):
    calls = []
    real = os.killpg
    monkeypatch.setattr(runner.os, "killpg", lambda pid, sig: calls.append(pid) or real(pid, sig))
    assert isinstance(run(run_lint(TARGET, None, command=fake("ok"))), Report)
    assert calls == []  # the child has exited and been reaped: its pid is no longer ours


def test_failure_paths_signal_the_group_of_the_live_child_exactly_once(monkeypatch, tmp_path):
    calls = []
    real = os.killpg
    monkeypatch.setattr(runner.os, "killpg", lambda pid, sig: calls.append(pid) or real(pid, sig))
    pidfile = tmp_path / "pids"
    with pytest.raises(RunError):
        run(run_lint(TARGET, None, command=fake("hang", pidfile), timeout_s=0.5))
    assert calls == pids_of(pidfile)


def test_the_comment_does_not_claim_the_pid_is_safe_on_the_success_path():
    source = (HERE.parent / "vetlayer_site" / "runner.py").read_text()
    assert "Before the child is reaped its pid cannot be reused" not in source
