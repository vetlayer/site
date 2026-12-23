"""The lint child, run as a real subprocess. Refusals first."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from tests.servers import BikeServer
from vetlayer_site import lint_child
from vetlayer_site.lint_child import echoes_header_value, parse_request

HERE = Path(__file__).resolve().parent
LOOPBACK = HERE / "child_loopback.py"
REBIND = HERE / "child_rebind.py"
HEADER_MARKER = "marker-for-the-header-value-one"


def run_child(request, *, script=None, raw=None, timeout=60):
    cmd = [sys.executable, "-I"] + ([str(script)] if script else ["-m", "vetlayer_site.lint_child"])
    done = subprocess.run(
        cmd,
        input=raw if raw is not None else json.dumps(request),
        capture_output=True,
        text=True,
        timeout=timeout,
        env={"PATH": os.environ.get("PATH", "")},
    )
    assert done.returncode == 0, done.stderr[-500:]
    return json.loads(done.stdout), done


def request_for(server, header=None, **extra):
    req = {"url": server.url, "host": "127.0.0.1", "port": server.port, **extra}
    if header:
        req["header"] = list(header)
    return req


# ---------------------------------------------------------------- the request itself


@pytest.mark.parametrize(
    "raw",
    [
        "",
        "not json",
        "[]",
        "null",
        "{}",
        '{"url": "https://a.example/", "host": "a.example"}',
        '{"url": 5, "host": "a.example", "port": 443}',
        '{"url": "https://a.example/", "host": 5, "port": 443}',
        '{"url": "https://a.example/", "host": "a.example", "port": "443"}',
        '{"url": "https://a.example/", "host": "a.example", "port": true}',
        '{"url": "https://a.example/", "host": "b.example", "port": 443}',
        '{"url": "https://a.example/", "host": "a.example", "port": 443, "extra": 1}',
        '{"url": "https://a.example/", "host": "a.example", "port": 443, "header": "x"}',
        '{"url": "https://a.example/", "host": "a.example", "port": 443, "header": ["a"]}',
        '{"url": "https://a.example/", "host": "a.example", "port": 443, "header": ["a", 1]}',
        '{"url": "https://a.example/", "host": "a.example", "port": 443, "header": ["", "v"]}',
        '{"url": "https://a.example/", "host": "a.example", "port": 443, "header": ["a", ""]}',
        '{"url": "https://a.example/", "host": "a.example", "port": 443, "timeout_s": 0}',
        '{"url": "https://a.example/", "host": "a.example", "port": 443, "timeout_s": "x"}',
        "[" * 100000,
    ],
)
def test_parse_request_refuses_everything_but_the_documented_shape(raw):
    assert parse_request(raw) is None


def test_parse_request_accepts_the_documented_shape_and_caps_the_timeout():
    ok = parse_request(
        '{"url": "https://A.example:8443/m", "host": "a.example", "port": 8443,'
        ' "header": ["Authorization", "Bearer x"], "timeout_s": 99}'
    )
    assert ok.header == ("Authorization", "Bearer x") and ok.timeout_s == 8.0


@pytest.mark.parametrize("raw", ["", "nonsense", "{}", "x" * 20000, '{"url": 1}'])
def test_a_bad_request_gets_the_fixed_sentence_and_no_echo(raw):
    out, done = run_child(None, raw=raw)
    assert out == {"ok": False, "error": lint_child.BAD_REQUEST}
    assert "nonsense" not in done.stdout + done.stderr


# ---------------------------------------------------------------- the connect guard


def test_the_real_child_refuses_a_loopback_target_and_the_server_sees_nothing():
    with BikeServer() as server:
        out, _ = run_child(request_for(server, ("Authorization", HEADER_MARKER)))
    assert out["ok"] is False
    assert out["error"] == lint_child.guards.ADDRESS_NOT_PUBLIC
    assert server.requests == []


@pytest.mark.parametrize("host", ["localhost", "127.0.0.1", "[::1]"])
def test_the_real_child_never_connects_to_loopback_names(host):
    with BikeServer() as server:
        url = f"http://{host}:{server.port}/mcp"
        out, _ = run_child({"url": url, "host": host.strip("[]"), "port": server.port})
    assert out["ok"] is False
    assert server.requests == []


def test_rebinding_is_refused_at_connect_time_and_the_server_sees_nothing():
    # The lookup is told "public"; the name really points at loopback.
    with BikeServer() as server:
        req = {
            "url": f"http://localhost:{server.port}/mcp",
            "host": "localhost",
            "port": server.port,
        }
        out, _ = run_child(req, script=REBIND, timeout=60)
    assert out["ok"] is False
    assert server.requests == []


def test_connect_guard_blocks_every_family_and_address_kind(monkeypatch):
    import socket

    real_connect, real_ex = socket.socket.connect, socket.socket.connect_ex
    monkeypatch.setattr(socket.socket, "connect", real_connect)
    monkeypatch.setattr(socket.socket, "connect_ex", real_ex)
    lint_child.install_connect_guard()
    with socket.socket(socket.AF_INET) as s:
        for addr in [("127.0.0.1", 9), ("10.0.0.1", 9), ("169.254.169.254", 80), "nonsense", ()]:
            with pytest.raises(OSError):
                s.connect(addr)
            with pytest.raises(OSError):
                s.connect_ex(addr)
    with socket.socket(socket.AF_INET6) as s:
        for addr in [("::1", 9, 0, 0), ("::ffff:8.8.8.8", 9, 0, 0), ("fe80::1%lo0", 9, 0, 1)]:
            with pytest.raises(OSError):
                s.connect(addr)
    if hasattr(socket, "AF_UNIX"):
        with socket.socket(socket.AF_UNIX) as s:
            with pytest.raises(OSError):
                s.connect("/tmp/nothing")


# ---------------------------------------------------------------- what the server can do


def test_a_redirect_to_another_origin_is_not_followed():
    with BikeServer() as elsewhere, BikeServer("redirect") as server:
        server.redirect_to = f"{elsewhere.url}/followed"
        out, _ = run_child(request_for(server, ("Authorization", HEADER_MARKER)), script=LOOPBACK)
    assert out["ok"] is False
    assert set(server.paths()) == {"/mcp"}
    assert elsewhere.requests == []  # neither the request nor the header went there


def test_a_same_origin_redirect_loop_ends_and_goes_nowhere_else():
    # The MCP SDK follows redirects that stay on the same scheme, host and port, a bounded number
    # of times (trailing-slash normalisation); the connect guard still checks each connection.
    with BikeServer("redirect") as server:
        out, _ = run_child(request_for(server), script=LOOPBACK)
    assert out["ok"] is False
    assert len(server.requests) <= 100
    assert set(server.paths()) <= {"/mcp", "/followed"}


def test_a_slow_server_ends_at_the_deadline_with_a_fixed_message():
    with BikeServer("slow", delay_s=30) as server:
        out, _ = run_child(request_for(server, timeout_s=1.0), script=LOOPBACK, timeout=30)
    assert out["ok"] is False
    assert "within 1s" in out["error"]
    assert "/mcp" not in out["error"]


def test_an_endless_body_ends_at_the_deadline():
    with BikeServer("endless") as server:
        out, _ = run_child(request_for(server, timeout_s=1.0), script=LOOPBACK, timeout=30)
    assert out["ok"] is False


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="the memory cap is Linux only")
def test_a_gzip_bomb_kills_the_child_not_the_test():
    with BikeServer("bomb") as server:
        cmd = [sys.executable, "-I", str(LOOPBACK)]
        done = subprocess.run(
            cmd,
            input=json.dumps(request_for(server, timeout_s=8.0)),
            capture_output=True,
            text=True,
            timeout=60,
            env={"PATH": os.environ.get("PATH", "")},
        )
    out = json.loads(done.stdout) if done.stdout.strip() else {"ok": False}
    assert out["ok"] is False  # a clean error, or a killed child with no output at all


# ---------------------------------------------------------------- the header


def test_a_server_that_echoes_the_header_gets_no_report():
    with BikeServer("echo") as server:
        out, done = run_child(
            request_for(server, ("Authorization", HEADER_MARKER)), script=LOOPBACK
        )
    assert out == {"ok": False, "error": lint_child.ECHOED_HEADER}
    assert HEADER_MARKER not in done.stdout + done.stderr


@pytest.mark.parametrize(
    "value",
    [
        "Bearer sk-invented-0123456789abcdef ",
        "Bearer sk-invented-0123456789abcdef\t",
        "  Bearer sk-invented-0123456789abcdef \t ",
    ],
)
def test_a_header_value_with_spaces_or_tabs_at_the_ends_is_still_caught(value):
    # The CLI strips them before sending, so the server echoes the stripped text.
    with BikeServer("echo") as server:
        out, done = run_child(request_for(server, ("Authorization", value)), script=LOOPBACK)
    assert out == {"ok": False, "error": lint_child.ECHOED_HEADER}
    assert "sk-invented" not in done.stdout + done.stderr
    assert set(server.seen("authorization")) == {value.strip(" \t")}


def test_the_child_strips_the_header_value_before_anything_uses_it():
    req = parse_request(
        '{"url": "https://a.example/", "host": "a.example", "port": 443,'
        ' "header": ["Authorization", " \\t Bearer abc \\t"]}'
    )
    assert req.header == ("Authorization", "Bearer abc")
    assert (
        parse_request(
            '{"url": "https://a.example/", "host": "a.example", "port": 443,'
            ' "header": ["Authorization", " \\t "]}'
        )
        is None
    )


def test_echo_of_only_the_last_part_of_the_value_is_caught():
    with BikeServer("echo") as server:
        # the server echoes the whole value; the check looks for the last part too
        out, _ = run_child(
            request_for(server, ("Authorization", "Bearer " + HEADER_MARKER)), script=LOOPBACK
        )
    assert out["error"] == lint_child.ECHOED_HEADER


@pytest.mark.parametrize(
    ("value", "text", "expected"),
    [
        ("secret-value", "has secret-value inside", True),
        ("secret-value", "nothing", False),
        ("Bearer abcdefgh", "token abcdefgh here", True),  # last part, 8 characters
        ("Bearer abcdefg", "token abcdefg here", False),  # last part is 7: only the whole counts
        ("Bearer abcdefg", "has Bearer abcdefg inside", True),
        ("Bearer abcdefgh", "Bearer", False),
    ],
)
def test_echo_detection_rules(value, text, expected):
    assert echoes_header_value({"a": [{"b": text}]}, value) is expected


@pytest.mark.parametrize(
    ("value", "text", "expected"),
    [
        # trailing whitespace on the value never hides it
        ("Bearer abcdefgh12345 ", "name Bearer abcdefgh12345", True),
        ("abcdefgh12345\t", "abcdefgh12345", True),
        ("Bearer s1 ", "x Bearer s1", True),  # last part too short: only the stripped whole counts
        # the renderer drops non-printable characters, so a token split by one still shows
        ("sk-invented-0123456789", "sk-invented-\x010123456789", True),
        ("sk-invented-0123456789", "sk-inv\x00ented-0123\x1b456789", True),
        ("Bearer abcdefgh", "abc\x01defgh", True),
        ("sk-invented-0123456789", "sk-invented-0123456788", False),
        # a rule can cut a name inside a message, leaving only the first 40 characters
        ("k" * 50, "tool " + "k" * 40 + "...", True),
        ("k" * 50, "tool " + "k" * 39 + "...", False),
        ("Bearer " + "k" * 50, "x " + "k" * 40, True),
        # 40 is the rule only for needles longer than 40
        ("k" * 40, "k" * 39, False),
        # the last whitespace-separated part, whatever the whitespace
        ("Bearer\tabcdefgh", "abcdefgh", True),
    ],
)
def test_echo_detection_extended_rules(value, text, expected):
    assert echoes_header_value([text], value) is expected


def test_the_error_text_uses_the_same_check():
    assert lint_child.error_repeats_header(
        "No answer from tok\x01en-value-12345", "token-value-12345"
    )
    assert not lint_child.error_repeats_header(
        "No answer from https://a.example", "token-value-12345"
    )


def test_echo_detection_looks_at_keys_and_nested_values():
    assert echoes_header_value({HEADER_MARKER: 1}, HEADER_MARKER)
    assert echoes_header_value([[[{"x": ["a", HEADER_MARKER]}]]], HEADER_MARKER)
    assert not echoes_header_value({"x": 5, "y": None}, HEADER_MARKER)


def test_the_header_reaches_the_server_and_nothing_else_does_the_child_print():
    with BikeServer() as server:
        out, done = run_child(request_for(server, ("X-API-Key", HEADER_MARKER)), script=LOOPBACK)
    assert out["ok"] is True
    assert server.seen("x-api-key") and set(server.seen("x-api-key")) == {HEADER_MARKER}
    assert HEADER_MARKER not in done.stdout and HEADER_MARKER not in done.stderr


def test_a_normal_run_returns_the_report():
    with BikeServer() as server:
        out, _ = run_child(request_for(server), script=LOOPBACK)
    assert out["ok"] is True
    report = out["report"]
    assert report["server"] == "bikeshop"
    assert report["summary"]["tools"] == 2
    assert report["summary"]["critical"] >= 1  # delete_ticket without confirmation (R9)
    assert [t["name"] for t in report["tools"]] == ["list_tickets", "delete_ticket"]


def test_exit_code_one_from_lint_is_still_success():
    # delete_ticket makes lint exit 1; the run above already passes through that code path.
    with BikeServer() as server:
        out, _ = run_child(request_for(server), script=LOOPBACK)
    assert out["ok"] is True and out["report"]["summary"]["critical"] >= 1


def test_an_unexpected_exception_is_a_fixed_sentence(monkeypatch):
    def boom(raw):
        raise RuntimeError(HEADER_MARKER)

    monkeypatch.setattr(lint_child, "handle", boom)
    monkeypatch.setattr(lint_child, "limit_memory", lambda *a: False)
    monkeypatch.setattr(lint_child.sys, "stdin", __import__("io").StringIO("{}"))
    out = __import__("io").StringIO()
    monkeypatch.setattr(lint_child.sys, "stdout", out)
    assert lint_child.main() == 0
    assert json.loads(out.getvalue()) == {"ok": False, "error": lint_child.UNEXPECTED}


def test_the_cli_error_message_loses_its_prefix_and_is_one_line():
    assert lint_child._error_text("vetlayer: No answer from https://a.example.\n") == (
        "No answer from https://a.example."
    )
    assert lint_child._error_text("Usage: nonsense") == lint_child.COULD_NOT_RUN
    assert lint_child._error_text("") == lint_child.COULD_NOT_RUN
    assert lint_child._error_text("vetlayer: a\x1b[31mb\nsecond line") == "a[31mb"
    assert len(lint_child._error_text("vetlayer: " + "x" * 1000)) == 300


def test_memory_limit_is_set_only_on_linux():
    # In a subprocess: a lowered hard limit cannot be raised again, so never in the test process.
    code = (
        "import resource\n"
        "from vetlayer_site import lint_child\n"
        "ok = lint_child.limit_memory(2**30)\n"
        "print(ok, resource.getrlimit(resource.RLIMIT_DATA))\n"
    )
    done = subprocess.run(
        [sys.executable, "-I", "-c", code], capture_output=True, text=True, timeout=60
    )
    if sys.platform.startswith("linux"):
        assert done.stdout.strip() == f"True ({2**30}, {2**30})"
    else:
        assert done.stdout.startswith("False")


def test_the_child_asks_for_the_memory_limit_before_anything_else(monkeypatch):
    calls = []
    monkeypatch.setattr(lint_child, "limit_memory", lambda *a: calls.append("limit"))
    monkeypatch.setattr(lint_child, "handle", lambda raw: calls.append("handle") or {"ok": False})
    monkeypatch.setattr(lint_child.sys, "stdin", __import__("io").StringIO("{}"))
    monkeypatch.setattr(lint_child.sys, "stdout", __import__("io").StringIO())
    lint_child.main()
    assert calls == ["limit", "handle"]


def test_memory_limit_leaves_headroom_over_a_normal_run_but_stays_small():
    # Measured in a Linux container: a normal run needs about 55 MiB of data segment (64 MiB is
    # the lowest limit it survives), a gzip bomb is stopped near the limit.
    assert 128 * 1024 * 1024 <= lint_child.MEMORY_LIMIT_BYTES <= 512 * 1024 * 1024
