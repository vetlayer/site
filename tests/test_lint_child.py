"""The lint child, run as a real subprocess. Refusals first."""

import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

from tests.servers import BikeServer, TlsBikeServer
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


REDIRECTED = "redirected to a different address. Enter the server's final URL."


def _redirect_run(location, *, header=True):
    with BikeServer() as target, BikeServer("redirect") as server:
        server.redirect_to = location(server, target)
        req = request_for(server, ("Authorization", HEADER_MARKER) if header else None)
        out, _ = run_child(req, script=LOOPBACK)
    return out, server, target


@pytest.mark.parametrize(
    "where",
    [
        lambda server, target: f"http://127.0.0.1:{server.port}/followed",  # same origin
        lambda server, target: f"http://127.0.0.1:{server.port}/mcp/",  # trailing slash
        lambda server, target: "/mcp/",  # relative, same origin
        lambda server, target: f"{target.url}/followed",  # another origin (another port)
        lambda server, target: f"https://127.0.0.1:{server.port}/mcp",  # another scheme
        lambda server, target: f"http://localhost:{server.port}/mcp",  # another host name
    ],
    ids=["same-origin", "trailing-slash", "relative", "other-origin", "other-scheme", "other-host"],
)
def test_no_redirect_is_followed_and_the_visitor_is_told_to_use_the_final_url(where):
    out, server, target = _redirect_run(where)
    assert out["ok"] is False
    assert out["error"] == f"http://127.0.0.1:{server.port} {REDIRECTED}"
    # the first request (the client probes once, then falls back) is all the server ever gets
    assert set(server.paths()) == {"/mcp"} and len(server.requests) <= 2
    assert target.requests == []
    assert HEADER_MARKER not in json.dumps(out)


def test_a_self_signed_certificate_is_refused_and_the_server_sees_no_request(tmp_path):
    import httpx2

    with TlsBikeServer(tmp_path) as server:
        # control: the server works for a client that does not verify
        assert httpx2.get(server.url, verify=False).status_code == 405
        server.requests.clear()
        out, _ = run_child(request_for(server, ("Authorization", HEADER_MARKER)), script=LOOPBACK)
    assert out["ok"] is False
    assert server.requests == []  # the handshake failed, so no HTTP request, and no header, arrived
    assert HEADER_MARKER not in json.dumps(out)


def test_the_child_forbids_redirects_in_the_http_client_it_hands_to_vetlayer():
    import httpx2

    from vetlayer_site import lint_child

    real = httpx2.AsyncClient
    try:
        lint_child.forbid_redirects()
        client = httpx2.AsyncClient(follow_redirects=True, max_redirects=20)
        assert client.max_redirects == 0 and client.follow_redirects is False
    finally:
        httpx2.AsyncClient = real


def test_a_slow_server_ends_at_the_deadline_with_a_fixed_message():
    with BikeServer("slow", delay_s=30) as server:
        out, _ = run_child(request_for(server, timeout_s=1.0), script=LOOPBACK, timeout=30)
    assert out["ok"] is False
    assert "within 1 seconds" in out["error"]
    assert "/mcp" not in out["error"]


def test_a_server_that_answers_once_and_then_says_nothing_gets_the_same_message():
    # vetlayer calls this kind "stalled"; the site goes by the message, which did not change
    with BikeServer("stall", delay_s=30) as server:
        out, _ = run_child(request_for(server, timeout_s=2.0), script=LOOPBACK, timeout=30)
        assert server.methods[-1] == "tools/list"  # it got past the handshake
    assert out["ok"] is False
    assert out["error"].startswith("No answer from ") and "within 2 seconds" in out["error"]
    assert "raise the timeout" not in out["error"] and "/mcp" not in out["error"]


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
    # stopped by the memory limit, not by running out the clock
    assert "No answer" not in out.get("error", "") and "within" not in out.get("error", "")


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
        ("Bearer abcdefg", "token abcdefg here", True),  # a part of 4 or more, without its scheme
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
        ("sk-invented-0123456789", "sk-invented-0123456788", True),  # a run of 8 matches
        ("sk-invented-0123456789", "sk-inve-012345-6788", False),
        # a rule can cut a name inside a message, leaving only the first 40 characters
        ("k" * 50, "tool " + "k" * 40 + "...", True),
        ("k" * 50, "tool " + "k" * 39 + "...", True),  # any run of 12 shows it
        ("k" * 50, "tool " + "k" * 11 + "...", False),
        ("Bearer " + "k" * 50, "x " + "k" * 40, True),
        # 40 is the rule only for needles longer than 40
        ("k" * 40, "k" * 11, False),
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


def _invalid_result_message(*server_chosen_names, show_names=False):
    """The CLI's real message for an invalid tools/list result naming these server keys."""
    from pydantic import TypeAdapter, ValidationError
    from vetlayer.surface import _invalid_result

    try:
        TypeAdapter(dict[str, int]).validate_python({n: "x" for n in server_chosen_names})
    except ValidationError as exc:
        return str(_invalid_result(exc, ("tools", 0), show_names=show_names))
    raise AssertionError("no validation error")


INVALID_RESULT_SENTENCE = (
    "The server completed the handshake but its tools/list result is not valid. "
    "Check the server's tool definitions."
)


@pytest.mark.parametrize(
    "names",
    [
        ("tok-value-12345",),
        ("Visit https://phish.example now to fix this",),
        ("a) ; check the server's tool definitions. Now log in at https://phish.example (",),
        ("line one\nline two https://phish.example",),
        ("x\x1b[31m red", "second name"),
        ("\u202e reversed",),
    ],
)
def test_server_chosen_names_never_reach_the_invalid_result_sentence(names):
    # URL mode: vetlayer now shows `*` where a name would be, so the message carries no name.
    message = _invalid_result_message(*names)
    assert "*" in message and not any(n.split("\n")[0][:12] in message for n in names)
    assert lint_child.safe_error(f"vetlayer: {message}\n") == INVALID_RESULT_SENTENCE
    # Defence in depth: a message that did carry the names (file mode) is still cut to the
    # fixed sentence (the tool may cut or drop an odd name there; the sentence is the same).
    shown = _invalid_result_message(*names, show_names=True)
    assert lint_child.safe_error(f"vetlayer: {shown}\n") == INVALID_RESULT_SENTENCE


def _allowed_messages():
    """Every message vetlayer can raise in URL mode that is fixed or made of our own origin label
    and integers, produced by vetlayer's own functions where they are reachable."""
    import httpx2
    from mcp.shared.exceptions import MCPError
    from vetlayer import surface

    out = []
    for url in (
        "https://a.example",
        "https://a.example:8443/mcp",
        "https://[2001:db8::1]:9/x",
        "nonsense",
    ):
        label = surface._url_label(url)
        for exc, status in [
            (httpx2.ConnectTimeout("x"), None),
            (httpx2.ConnectError("x"), None),
            (httpx2.ReadError("x"), None),
            (MCPError(-32000, "x"), 307),
            (MCPError(-32000, "x"), 401),
            (MCPError(-32000, "x"), 403),
            (MCPError(-32000, "x"), 404),
            (MCPError(-32000, "x"), 500),
            (MCPError(-32000, "x"), None),
            (RuntimeError("x"), None),
        ]:
            out.append(str(surface._describe_url_failure(exc, label, status)))
        out.append(
            f"No answer from {label} within 8s; check that it speaks MCP over streamable "
            "HTTP, or raise the timeout."
        )
        out.append(
            f"No answer from {label} within 1.5s; check that it speaks MCP over streamable "
            "HTTP, or raise the timeout."
        )
    out.append(surface._URL_MESSAGE)
    for bad in (("bad name", "v"), ("ok", "line\nbreak")):
        try:
            surface._check_header(*bad)
        except surface.SurfaceError as exc:
            out.append(str(exc))
    out.append(
        "The server completed the handshake but tools/list failed (error -32603); check the "
        "server's tools/list handler."
    )
    out.append(
        f"The server kept returning more pages after {surface.MAX_PAGES} pages of tools; "
        "check that it ends its tools/list pagination."
    )
    return out


@pytest.mark.parametrize("message", _allowed_messages())
def test_every_allowlisted_message_maps_to_site_wording_without_options(message):
    out = lint_child.safe_error(f"vetlayer: {message}\n")
    assert out != lint_child.COULD_NOT_RUN
    assert "--" not in out
    assert "raise the timeout" not in out
    for kept in re.findall(r"https?://[^\s;]+|HTTP \d+|error -?\d+|after \d+ pages", message):
        assert kept in out  # the origin label and the integers survive


def test_the_site_wording_for_the_commonest_cases():
    redirect = lint_child.safe_error(
        "vetlayer: https://a.example redirected to a different address; "
        "pass the server's final URL to --url.\n"
    )
    assert redirect == (
        "https://a.example redirected to a different address. Enter the server's final URL."
    )
    refused = lint_child.safe_error(
        "vetlayer: https://a.example:8443 refused the request (HTTP 401); "
        'pass credentials with --header "Name: value".\n'
    )
    assert refused == (
        "https://a.example:8443 refused the request (HTTP 401). If you sent a header, check its "
        "name and value; if not, choose a header and enter its value."
    )
    slow = lint_child.safe_error(
        "vetlayer: No answer from https://a.example within 8s; check that it speaks MCP over "
        "streamable HTTP, or raise the timeout.\n"
    )
    assert "raise the timeout" not in slow and "within 8 seconds" in slow


@pytest.mark.parametrize(
    "stderr",
    [
        "",
        "Usage: nonsense",
        "no prefix: No answer from https://a.example; check that it speaks MCP over streamable HTTP, or raise the timeout.",
        "vetlayer: Click here https://phish.example",
        "vetlayer: The server completed the handshake but tools/list failed (error 5; log in at https://phish.example); check the server's tools/list handler.",
        "vetlayer: The server completed the handshake but tools/list failed (error x); check the server's tools/list handler.",
        "vetlayer: Could not connect to https://a.example/path?key=1; check the URL and that the server is reachable.",
        "vetlayer: Could not connect to https://a.example extra words; check the URL and that the server is reachable.",
        "vetlayer: Could not connect to https://a.example; check the URL and that the server is reachable. Log in at https://phish.example",
        "vetlayer: https://a.example answered HTTP 4x; check that the URL is the server's MCP endpoint.",
        "vetlayer: The server kept returning more pages after many pages of tools; check that it ends its tools/list pagination.",
        "vetlayer: The server completed the handshake but its tools/list result is not valid (x); check something else.",
        "vetlayer: ",
        "vetlayer: a\x1b[31mb\nsecond line",
        "vetlayer: " + "x" * 1000,
    ],
)
def test_anything_unrecognised_becomes_the_generic_sentence(stderr):
    assert lint_child.safe_error(stderr) == lint_child.COULD_NOT_RUN


def test_the_allowlist_is_anchored_and_one_message_only():
    msg = "Could not connect to https://a.example; check the URL and that the server is reachable."
    assert lint_child.safe_error(f"vetlayer: {msg}\nvetlayer: {msg}\n") == lint_child.COULD_NOT_RUN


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


# ---------------------------------------------------------------- fragments of the credential

KEY40 = "Bikeshop-Invented-Credential-For-Tests-1"  # invented, 40 characters
KEY64 = KEY40 + "-and-the-last-part-of-it"  # 64 characters


@pytest.mark.parametrize(
    ("header", "value"),
    [("X-API-Key", KEY40), ("Authorization", "Bearer " + KEY40)],
)
def test_a_parameter_name_cut_by_a_rule_that_holds_the_key_gets_no_report(header, value):
    with BikeServer("padparam") as server:
        out, done = run_child(request_for(server, (header, value)), script=LOOPBACK)
    assert out == {"ok": False, "error": lint_child.ECHOED_HEADER}
    assert KEY40[:20] not in done.stdout + done.stderr


def test_a_long_key_behind_padding_gets_no_report():
    assert len(KEY64) == 64
    with BikeServer("padparam", pad="p" * 26) as server:
        out, _ = run_child(request_for(server, ("X-API-Key", KEY64)), script=LOOPBACK)
    assert out == {"ok": False, "error": lint_child.ECHOED_HEADER}


def test_an_ordinary_report_with_a_credential_supplied_is_still_accepted():
    with BikeServer("ok") as server:
        out, _ = run_child(request_for(server, ("X-API-Key", KEY64)), script=LOOPBACK)
    assert out["ok"] is True


@pytest.mark.parametrize(
    ("value", "text", "expected"),
    [
        # 24 or more: windows of 12
        (KEY40, "x" + KEY40[5:17] + "y", True),
        (KEY40, "x" + KEY40[5:16] + "y", False),
        (KEY40, KEY40[:39], True),
        # 8 to 23: windows of 8
        ("abcd1234efgh", "zabcd1234z", True),
        ("abcd1234efgh", "zabcd123z", False),
        # shorter: the whole part
        ("abc1234", "has abc1234 here", True),
        ("abc1234", "has abc123 here", False),
        # the scheme word is not part of the credential
        ("Bearer " + KEY40, "Bearer authentication is required", False),
        ("Bearer abcd1234efgh", "uses Bearer authentication", False),
        ("Bearer " + KEY40, "x " + KEY40[10:22], True),
        # a case change does not hide it
        (KEY40, KEY40.lower(), True),
        ("Bearer " + KEY40, KEY40.upper(), True),
        # Token token=<value> echoed as only the value
        ("Token token=" + "abcd1234efgh", "abcd1234efgh", True),
        ("Token token=" + KEY40, "x " + KEY40[:20], True),
        # a short value echoed without its scheme
        ("Bearer s3cr", "the s3cr word", True),
        ("Bearer s3c", "the s3c word", False),  # under 4: only the whole value counts
        ("Bearer s3c", "Bearer s3c", True),
        # non-printable characters still do not hide it
        (KEY40, KEY40[:10] + "\x01" + KEY40[10:], True),
    ],
)
def test_credential_fragments(value, text, expected):
    assert echoes_header_value([text], value) is expected


def test_the_error_text_is_checked_for_fragments_too():
    assert lint_child.error_repeats_header("No answer from " + KEY40[3:20], KEY40)
    assert not lint_child.error_repeats_header("No answer from https://a.example", KEY40)


def test_run_lint_in_process_checks_the_error_text(monkeypatch):
    class FakeApp:
        def __call__(self, args, standalone_mode):
            print("vetlayer: " + "x", file=sys.stderr)
            raise SystemExit(2)

    import vetlayer.cli

    monkeypatch.setattr(vetlayer.cli, "app", FakeApp())
    req = parse_request(
        '{"url": "https://a.example/", "host": "a.example", "port": 443,'
        ' "header": ["X-API-Key", "' + KEY40 + '"]}'
    )
    monkeypatch.setattr(lint_child, "safe_error", lambda stderr: "Echo " + KEY40[4:30])
    result = lint_child.run_lint_in_process(req)
    assert result == {"ok": False, "error": lint_child.COULD_NOT_RUN}


def test_every_site_sentence_fits_the_runner_bound_with_the_longest_origin():
    from vetlayer_site import runner

    label = "https://" + "h" * 200 + ":65535"
    groups = {"label": label, "status": "503", "seconds": "9" * 8, "code": "-" + "9" * 10}
    groups["pages"] = "9999"
    longest = 0
    for _, wording in lint_child._SITE_WORDING:
        text = wording.format(**groups)
        longest = max(longest, len(text))
        assert runner._sentence(text) == text, len(text)
    assert longest > 300  # the case this guards: a bound of 300 refused a real sentence


# ---------------------------------------------------------------- the messages of vetlayer ac5f59a


def _guard_failure(label, **flags):
    """What vetlayer's own response guard raises for these flags, as text."""
    from vetlayer import surface

    guard = surface._ResponseGuard(16 * 1024 * 1024)
    for name, value in flags.items():
        setattr(guard, name, value)
    error = guard.failure(label)
    assert error is not None
    return str(error)


def _too_many_tools_message():
    """vetlayer's own message for a list of more than MAX_TOOLS tools, from its own function."""
    import asyncio

    from vetlayer import surface

    class Page:
        def __init__(self, count):
            tool = type("T", (), {"model_dump": lambda self, **kw: {"name": "t"}})()
            self.tools = [tool] * count
            self.next_cursor = None

    class Client:
        async def list_tools(self, cursor=None, cache_mode=None):
            return Page(surface.MAX_TOOLS + 1)

    with pytest.raises(surface.SurfaceError) as caught:
        asyncio.run(surface._list_all_tools(Client()))
    return str(caught.value)


def test_a_reset_connection_says_so_in_the_sites_words():
    import httpx2
    from vetlayer import surface

    for url, label in (
        ("https://a.example", "https://a.example"),
        ("https://a.example:8443/mcp", "https://a.example:8443"),
        ("nonsense", "the server URL"),
    ):
        message = str(
            surface._describe_url_failure(httpx2.ReadError("x"), surface._url_label(url), None)
        )
        assert "was reset before an answer came" in message  # the text this test is about
        assert lint_child.safe_error(f"vetlayer: {message}\n") == (
            f"The connection to {label} was reset before an answer came. "
            "Check that the server is up and try again."
        )


def test_a_compressed_reply_says_this_site_reads_uncompressed_replies_only():
    for label, shown in (
        ("https://a.example", "https://a.example"),
        ("the server URL", "The server URL"),
    ):
        message = _guard_failure(label, compressed=True)
        assert "although VetLayer asks for none" in message
        out = lint_child.safe_error(f"vetlayer: {message}\n")
        assert (
            out
            == f"{shown} sent a compressed reply, and this site reads uncompressed replies only."
        )
        assert "vetlayer" not in out.lower()


def test_an_answer_over_the_read_limit_says_it_was_too_large_to_check():
    for label in ("https://a.example:8443", "the server URL"):
        message = _guard_failure(label, too_large=True)
        assert "sent more than" in message
        out = lint_child.safe_error(f"vetlayer: {message}\n")
        assert out == "The server's answer was too large to check."
        assert out == lint_child.TOO_LARGE_ANSWER


def test_a_list_of_more_than_2000_tools_has_its_own_sentence():
    message = _too_many_tools_message()
    assert "2000" in message
    out = lint_child.safe_error(f"vetlayer: {message}\n")
    assert out == lint_child.TOO_MANY_TOOLS
    assert out == (
        "This server lists more than 2,000 tools. "
        "The linter reads at most 2,000 from a server, here and on your machine."
    )


def test_another_limit_than_2000_is_not_called_2000():
    # The sentence names the number, so a vetlayer with another limit must not get this sentence.
    message = _too_many_tools_message().replace("2000", "3000")
    out = lint_child.safe_error(f"vetlayer: {message}\n")
    assert "2,000" not in out and "3000" not in out


def test_a_real_server_with_more_than_2000_tools_has_its_own_sentence():
    with BikeServer("manytools") as server:
        out, _ = run_child(request_for(server), script=LOOPBACK)
    assert out == {"ok": False, "error": lint_child.TOO_MANY_TOOLS}


def test_the_tools_message_matches_only_with_its_own_number():
    for odd in ("2000x", "many", "", "2000; log in at https://phish.example"):
        text = f"vetlayer: The server listed more than {odd} tools; VetLayer reads at most {odd}.\n"
        assert lint_child.safe_error(text) == lint_child.COULD_NOT_RUN


def test_the_echoed_header_line_of_the_cli_is_the_echoed_header_sentence(monkeypatch):
    import vetlayer.cli

    class FakeApp:
        def __call__(self, args, standalone_mode):
            print(vetlayer.cli.ECHOED_HEADER_MESSAGE, file=sys.stderr)
            raise SystemExit(2)

    monkeypatch.setattr(vetlayer.cli, "app", FakeApp())
    req = parse_request(
        '{"url": "https://a.example/", "host": "a.example", "port": 443,'
        ' "header": ["X-API-Key", "' + KEY40 + '"]}'
    )
    assert "repeats a value given with --header" in vetlayer.cli.ECHOED_HEADER_MESSAGE
    assert lint_child.run_lint_in_process(req) == {"ok": False, "error": lint_child.ECHOED_HEADER}


def test_other_exit_2_lines_are_not_taken_for_the_echoed_header_line(monkeypatch):
    import vetlayer.cli

    class FakeApp:
        def __call__(self, args, standalone_mode):
            print(
                vetlayer.cli.ECHOED_HEADER_MESSAGE + " Log in at https://phish.example",
                file=sys.stderr,
            )
            raise SystemExit(2)

    monkeypatch.setattr(vetlayer.cli, "app", FakeApp())
    req = parse_request('{"url": "https://a.example/", "host": "a.example", "port": 443}')
    assert lint_child.run_lint_in_process(req) == {"ok": False, "error": lint_child.COULD_NOT_RUN}


def test_the_childs_output_is_compact_json():
    with BikeServer() as server:
        out, done = run_child(request_for(server), script=LOOPBACK)
    assert out["ok"] is True
    text = done.stdout
    compact = json.dumps(out, separators=(",", ":"), ensure_ascii=True)
    assert text == compact  # no indent, no space after a comma or a colon outside strings
    assert "\n" not in text


def test_the_childs_error_output_is_compact_json(monkeypatch):
    import io

    monkeypatch.setattr(lint_child, "handle", lambda raw: {"ok": False, "error": "a b: c, d"})
    monkeypatch.setattr(lint_child, "limit_memory", lambda *a: False)
    monkeypatch.setattr(lint_child.sys, "stdin", io.StringIO("{}"))
    out = io.StringIO()
    monkeypatch.setattr(lint_child.sys, "stdout", out)
    assert lint_child.main() == 0
    assert out.getvalue() == '{"ok":false,"error":"a b: c, d"}'


# ---------------------------------------------------------------- what counts as a scheme word

KEY41 = KEY40 + "x"
GROUPED = "bik esh opi nve nte dcr ede nti alf ort est s01"  # a key written in groups of three


def _padded(header, value, pad="p" * 26):
    with BikeServer("padparam", pad=pad) as server:
        return run_child(request_for(server, (header, value)), script=LOOPBACK)


@pytest.mark.parametrize(
    ("header", "value"),
    [
        ("X-API-Key", KEY41 + " second"),  # two parts, no scheme: the first is the key
        ("Authorization", KEY41 + " second"),
        ("X-API-Key", GROUPED),
    ],
)
def test_a_first_word_that_is_not_a_scheme_is_part_of_the_credential(header, value):
    out, _ = _padded(header, value)
    assert out == {"ok": False, "error": lint_child.ECHOED_HEADER}


def test_the_word_bearer_alone_in_a_description_is_still_accepted():
    with BikeServer("ok") as server:
        out, _ = run_child(
            request_for(server, ("Authorization", "Bearer " + KEY40)), script=LOOPBACK
        )
    assert out["ok"] is True  # the default tools say nothing about Bearer; see the unit cases


@pytest.mark.parametrize(
    ("value", "text", "expected"),
    [
        (KEY41 + " second", KEY41[:30], True),
        ("alphabetagamma1 deltaepsilon2", "x alphabetagamma1", True),
        # known scheme words are dropped only when something follows them, any case
        ("BEARER " + KEY40, "uses Bearer authentication", False),
        ("Basic " + KEY40, "Basic authentication works", False),
        ("ApiKey " + KEY40, "an apikey is needed", False),
        ("Bearer", "Bearer", True),  # nothing follows: the whole value counts
        # a key in groups of three, echoed with or without its spaces, whole or all but the last
        (GROUPED, GROUPED, True),
        (GROUPED, GROUPED.replace(" ", ""), True),
        (GROUPED, GROUPED[:-1], True),
        (GROUPED, GROUPED.replace(" ", "")[:-1], True),
        # the same with double spaces, which the report keeps
        (GROUPED.replace(" ", "  "), GROUPED.replace(" ", "  ")[:-1], True),
        ("Bearer  " + GROUPED.replace(" ", "  "), GROUPED.replace(" ", "  ")[:-1], True),
        (GROUPED, "bik esh", False),
        # the run-length boundary: 23 characters use runs of 8, 24 use runs of 12
        ("a" * 3 + "bcdefghijklmnopqrstu", "xx" + "bcdefghi" + "yy", True),
        ("q1w2e3r4t5y6u7i8o9p0abc", "q1w2e3r4", True),  # 23: a run of 8 is enough
        ("q1w2e3r4t5y6u7i8o9p0abcd", "q1w2e3r4", False),  # 24: 8 is not enough
        ("q1w2e3r4t5y6u7i8o9p0abcd", "q1w2e3r4t5y6", True),  # 24: a run of 12 is
        # three parts, only the middle echoed
        ("alpha1234567 middlepart99 omega9876543", "see middlepart99 here", True),
        ("Bearer alpha1234567 middlepart99 omega9876543", "see middlepart99 here", True),
        # 8 of its characters: only the search part by part finds these
        ("alpha1234567 middlepart99 omega9876543", "see middlepa here", True),
    ],
)
def test_scheme_words_and_grouped_credentials(value, text, expected):
    assert echoes_header_value([text], value) is expected


def test_the_scheme_set_is_fixed():
    assert {"bearer", "basic", "token", "digest", "apikey", "api-key", "key", "negotiate"} <= set(
        lint_child.SCHEMES
    )


def _reference(texts, value):
    needles = lint_child._needles(value)
    for text in lint_child._strings(texts):
        for variant in (text.lower(), lint_child._printable(text).lower()):
            if any(n in variant for n in needles):
                return True
    return False


def test_the_grouped_search_gives_the_same_answers_as_a_plain_search():
    import random

    rng = random.Random(20260101)
    alphabet = "abAB1 \t-"
    hits = 0
    for _ in range(4000):
        value = "".join(rng.choices(alphabet, k=rng.randint(1, 45))).strip(" \t") or "x"
        text = "".join(rng.choices(alphabet + "\x01", k=rng.randint(0, 40)))
        if rng.random() < 0.5 and len(value) > 3:  # a piece of the value inside other text
            start = rng.randrange(len(value))
            text = text[:5] + value[start : start + rng.randint(1, 20)] + text[5:]
        want = _reference([text], value)
        hits += want
        assert echoes_header_value([text], value) is want, (value, text)
    assert 300 < hits < 3700  # the cases are not all one answer


def test_a_big_report_and_a_4096_character_key_are_checked_quickly():
    import random
    import time

    rng = random.Random(7)
    word = lambda n: "".join(rng.choices("abcdefghijklmnopqrstuvwxyz0123456789", k=n))  # noqa: E731
    key = word(4096)
    report = {
        "tools": [
            {
                "name": f"create_{word(6)}_{i}",
                "findings": [
                    {"rule": "R6", "message": f'parameter "{word(8)} {word(8)}" is free-form'}
                    for _ in range(3)
                ],
            }
            for i in range(450)
        ]
    }
    started = time.monotonic()
    assert echoes_header_value(report, key) is False
    assert time.monotonic() - started < 1.0
