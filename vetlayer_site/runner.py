"""Run the lint child: a separate process with a deadline, an output cap and a slot limit.

The child (`lint_child`) gets its request on stdin, a minimal environment built from nothing, no
stderr and its own process group. The whole group is killed and reaped when the deadline passes,
when it prints too much and when the caller is cancelled, as long as the child itself is still
running at that moment. Once the child has exited it has been reaped and its pid may belong to an
unrelated process, so the group is never signalled then: a process the child started that outlives
it is not stopped here. The shipped child (`lint_child`) starts no other process. What it prints
is parsed and validated as a `Report`; nothing else it says is trusted.
"""

import asyncio
import contextlib
import json
import os
import signal
import sys
from collections.abc import Sequence

from vetlayer.render import Report

from vetlayer_site.guards import Target
from vetlayer_site.lint_child import REPORT_TOO_LARGE

DEFAULT_COMMAND: tuple[str, ...] = (sys.executable, "-I", "-m", "vetlayer_site.lint_child")
MAX_OUTPUT = 1024 * 1024
MAX_SENTENCE = 400  # the longest site sentence, with a 200-character host and a port, is 304

TIMEOUT = "The check took too long."
CRASHED = "The check could not be completed."
BAD_OUTPUT = "The check returned something unexpected."
BUSY = "The site is busy with other checks. Try again in a minute."


class RunError(Exception):
    """A run that did not give a report: an HTTP status and a fixed, visitor-readable sentence."""

    def __init__(self, status: int, sentence: str) -> None:
        super().__init__(sentence)
        self.status = status
        self.sentence = sentence


class RunSlots:
    """At most `max_concurrent` runs at once. `try_acquire` never waits: when full, the caller
    answers 503 straight away instead of queueing."""

    def __init__(self, max_concurrent: int) -> None:
        if max_concurrent < 1:
            raise ValueError("max_concurrent must be at least 1")
        self.max_concurrent = max_concurrent
        self.in_use = 0

    def try_acquire(self) -> bool:
        if self.in_use >= self.max_concurrent:
            return False
        self.in_use += 1
        return True

    def release(self) -> None:
        if self.in_use < 1:
            raise RuntimeError("released a slot that was not held")
        self.in_use -= 1


def child_environment() -> dict[str, str]:
    """The child's whole environment, built from nothing: no proxy variables, no secrets."""
    return {"PATH": "/usr/local/bin:/usr/bin:/bin", "LC_ALL": "C.UTF-8"}


def _kill_group(proc: asyncio.subprocess.Process) -> None:
    """SIGKILL the child's process group, but only while the child is still running.

    A child that has exited has been reaped, and its pid (which is the group id) may by now belong
    to an unrelated process, so it is never signalled. On the success path the child has exited;
    the lint child starts no other processes, so nothing is left behind.
    """
    if proc.returncode is not None:
        return
    with contextlib.suppress(ProcessLookupError, PermissionError):
        os.killpg(proc.pid, signal.SIGKILL)


async def _talk(proc: asyncio.subprocess.Process, payload: bytes, max_output: int) -> bytes | None:
    """Send the request and read the answer; None when the answer passed the cap."""
    assert proc.stdin is not None and proc.stdout is not None
    try:
        proc.stdin.write(payload)
        await proc.stdin.drain()
        proc.stdin.close()
    except (BrokenPipeError, ConnectionResetError):
        pass  # the child died early; what it printed, if anything, is judged below
    received = bytearray()
    while True:
        chunk = await proc.stdout.read(65536)
        if not chunk:
            break
        received += chunk
        if len(received) > max_output:
            return None  # stop reading here
    await proc.wait()
    return bytes(received)


def _sentence(value: object) -> str | None:
    if not isinstance(value, str) or not 0 < len(value) <= MAX_SENTENCE:
        return None
    return value if all(c.isprintable() for c in value) else None


def _judge(output: bytes, returncode: int | None) -> Report | RunError:
    if returncode != 0:
        return RunError(502, CRASHED)
    try:
        data = json.loads(output)
    except (ValueError, RecursionError):
        return RunError(502, BAD_OUTPUT)
    if not isinstance(data, dict) or not isinstance(data.get("ok"), bool):
        return RunError(502, BAD_OUTPUT)
    if not data["ok"]:
        status = 400 if data.get("refused") is True else 502
        return RunError(status, _sentence(data.get("error")) or CRASHED)
    try:
        return Report.model_validate(data.get("report"))
    except ValueError:
        return RunError(502, BAD_OUTPUT)


async def run_lint(
    target: Target,
    header: tuple[str, str] | None,
    *,
    command: Sequence[str] = DEFAULT_COMMAND,
    timeout_s: float = 10.0,
    max_output: int = MAX_OUTPUT,
) -> Report:
    """Lint `target` in a child process and return the validated Report, or raise RunError."""
    request: dict[str, object] = {"url": target.url, "host": target.host, "port": target.port}
    if header is not None:
        request["header"] = [header[0], header[1]]
    payload = json.dumps(request).encode("utf-8")

    try:
        proc = await asyncio.create_subprocess_exec(
            *command,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
            env=child_environment(),
            cwd="/",
            start_new_session=True,  # its own process group, so the whole group can be killed
        )
    except OSError:
        proc = None
    if proc is None:
        raise RunError(502, CRASHED)

    failure: RunError | None = None
    output: bytes | None = None
    try:
        try:
            async with asyncio.timeout(timeout_s):
                output = await _talk(proc, payload, max_output)
        except TimeoutError:
            failure = RunError(504, TIMEOUT)
        if failure is None and output is None:
            failure = RunError(502, REPORT_TOO_LARGE)
    finally:  # also on cancellation: no child outlives its run
        _kill_group(proc)
        with contextlib.suppress(Exception):
            await proc.wait()
    if failure is not None:
        raise failure
    assert output is not None
    outcome = _judge(output, proc.returncode)
    if isinstance(outcome, RunError):
        raise outcome
    return outcome
