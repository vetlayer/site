"""The lint child process: one run of `vetlayer lint --url`, in its own process.

Run as `python -I -m vetlayer_site.lint_child`. The parent writes one JSON object on stdin
(`url`, `host`, `port`, optional `header` as [name, value]) and reads one JSON object from stdout:
`{"ok": true, "report": {...}}` or `{"ok": false, "error": "..."}`.

The request comes on stdin and never on argv, because other processes can read argv and the
header is a credential. This process holds the only copy of it that is not in the parent.

Defences, in order:
1. a memory limit (Linux), so a huge or compressed answer kills this process and not the site;
2. a connect guard that checks the address of EVERY connection at the moment it is made, which
   closes DNS rebinding: the name may have resolved to a public address a moment ago;
3. the lint runs in this process through the real `vetlayer` command line, so the header never
   goes through argv;
4. a report that contains the header value or a run of it is refused: it is never stored.

Nothing here prints exception text: an unexpected failure is one fixed sentence.
"""

import contextlib
import io
import json
import re
import socket
import sys
from typing import Any
from urllib.parse import urlsplit

from vetlayer_site import guards

MAX_REQUEST_BYTES = 16384
LINT_TIMEOUT_S = 8.0
MEMORY_LIMIT_BYTES = 256 * 1024 * 1024  # a normal run uses about 55 MiB of data segment

BAD_REQUEST = "The check could not be started."
UNEXPECTED = "The check failed unexpectedly."
COULD_NOT_RUN = "The check could not be run."
ECHOED_HEADER = "The report contains part of the header value, so it was not kept."
# One sentence for every way a report is too large for this site; the runner and the app use it.
REPORT_TOO_LARGE = (
    "This server's report is too large for this page. Run the linter on your machine instead."
)
# The tool stops at this many whenever it reads a live server, so the page offers no command.
TOO_MANY_TOOLS = (
    "This server lists more than 2,000 tools. "
    "The linter reads at most 2,000 from a server, here and on your machine."
)
TOO_LARGE_ANSWER = "The server's answer was too large to check."
BLOCKED_CONNECTION = "blocked"  # the OSError text; the CLI never shows it


class _Request:
    def __init__(self, url: str, host: str, port: int, header: tuple[str, str] | None, timeout_s):
        self.url, self.host, self.port, self.header, self.timeout_s = (
            url,
            host,
            port,
            header,
            timeout_s,
        )


def limit_memory(limit: int = MEMORY_LIMIT_BYTES) -> bool:
    """Cap the data segment where the platform supports it (Linux). True when a cap was set."""
    if not sys.platform.startswith("linux"):
        return False
    try:
        import resource

        resource.setrlimit(resource.RLIMIT_DATA, (limit, limit))
    except (ImportError, ValueError, OSError):
        return False
    return True


def parse_request(raw: str) -> _Request | None:
    """The request, or None for anything that is not exactly the documented shape."""
    try:
        data = json.loads(raw)
    except (ValueError, RecursionError):
        return None
    if not isinstance(data, dict) or not {"url", "host", "port"} <= data.keys():
        return None
    if not set(data) <= {"url", "host", "port", "header", "timeout_s"}:
        return None
    url, host, port = data["url"], data["host"], data["port"]
    if not (isinstance(url, str) and isinstance(host, str)):
        return None
    if not isinstance(port, int) or isinstance(port, bool):
        return None
    header = data.get("header")
    if header is not None:
        if not (
            isinstance(header, list)
            and len(header) == 2
            and all(isinstance(part, str) for part in header)
            and header[0]
            and header[1]
        ):
            return None
        header = (header[0], header[1].strip(" \t"))  # as the CLI will send it
        if not header[1]:
            return None
    timeout = data.get("timeout_s", LINT_TIMEOUT_S)
    if isinstance(timeout, bool) or not isinstance(timeout, int | float) or not 0 < timeout:
        return None
    try:
        hostname = urlsplit(url).hostname
    except ValueError:
        return None
    if hostname is None or hostname.lower() != host.lower():
        return None
    return _Request(url, host, port, header, min(float(timeout), LINT_TIMEOUT_S))


def install_connect_guard() -> None:
    """Replace socket.socket.connect and connect_ex so each connection is checked when made.

    Only AF_INET and AF_INET6 are allowed, and the actual address must be public. Anything else
    raises, before the operating system is asked to connect: fail closed.
    """
    real_connect = socket.socket.connect
    real_connect_ex = socket.socket.connect_ex

    def check(sock: socket.socket, address: Any) -> None:
        if sock.family not in (socket.AF_INET, socket.AF_INET6):
            raise OSError(BLOCKED_CONNECTION)
        if not isinstance(address, tuple) or len(address) < 2:
            raise OSError(BLOCKED_CONNECTION)
        host = address[0]
        if not isinstance(host, str) or not guards.is_public_address(host):
            raise OSError(BLOCKED_CONNECTION)
        if len(address) >= 4 and address[3] != 0:  # an IPv6 scope id
            raise OSError(BLOCKED_CONNECTION)

    def connect(self: socket.socket, address: Any) -> None:
        check(self, address)
        return real_connect(self, address)

    def connect_ex(self: socket.socket, address: Any) -> int:
        check(self, address)
        return real_connect_ex(self, address)

    socket.socket.connect = connect  # type: ignore[method-assign]
    socket.socket.connect_ex = connect_ex  # type: ignore[method-assign]


def forbid_redirects() -> None:
    """Make every httpx2 client this process builds refuse to follow a redirect.

    The MCP SDK follows redirects that stay on the same origin, up to the client's
    `max_redirects`; with 0 it hands the redirect response back, vetlayer reports "redirected to
    a different address" and the visitor is told to use the final URL. Done before the CLI is
    imported, because vetlayer builds its client by looking up `httpx2.AsyncClient`.
    """
    import httpx2

    real = httpx2.AsyncClient

    class NoRedirectClient(real):  # type: ignore[misc, valid-type]
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            kwargs["follow_redirects"] = False
            kwargs["max_redirects"] = 0
            super().__init__(*args, **kwargs)

    httpx2.AsyncClient = NoRedirectClient  # type: ignore[misc]


def _strings(value: Any):
    """Every string in a JSON value, keys included."""
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for key, item in value.items():
            yield from _strings(key)
            yield from _strings(item)
    elif isinstance(value, list):
        for item in value:
            yield from _strings(item)


_LONG_PART = 24  # a credential part this long is searched by runs of _LONG_WINDOW characters
_LONG_WINDOW = 12
_MID_PART = 8  # from this length, runs of _MID_WINDOW characters
_MID_WINDOW = 8
_MIN_SHORT_PART = 4  # a shorter part is only searched as part of the whole value


def _printable(text: str) -> str:
    """The text as the renderer shows it: non-printable characters dropped."""
    return "".join(c for c in text if c.isprintable())


# Words that name how a credential is sent. Only these are dropped from the front of a value, and
# only when something follows: any other first word is part of the credential.
SCHEMES = frozenset(
    {
        "bearer",
        "basic",
        "token",
        "digest",
        "apikey",
        "api-key",
        "key",
        "negotiate",
        "hoba",
        "mutual",
        "scram-sha-1",
        "scram-sha-256",
        "vapid",
        "aws4-hmac-sha256",
        "dpop",
        "gnap",
        "ntlm",
        "oauth",
    }
)
_WINDOWED_UP_TO = 64  # needles up to this long are looked up by window; longer ones by `in`


def _runs(text: str) -> set[str]:
    """The search strings taken from one piece of credential: runs of 12 when it has 24 or more
    characters, runs of 8 from 8 to 23, the whole of it from 4 to 7, nothing under 4."""
    if len(text) >= _LONG_PART:
        width = _LONG_WINDOW
    elif len(text) >= _MID_PART:
        width = _MID_WINDOW
    elif len(text) >= _MIN_SHORT_PART:
        width = len(text)
    else:
        return set()
    return {text[i : i + width] for i in range(len(text) - width + 1)}


def _needles(value: str) -> set[str]:
    """What a report must not contain, all lower case.

    The whole value (end spaces and tabs stripped: the CLI strips them before it sends). Then the
    credential: the value without its first word when that word is a known scheme (`SCHEMES`) and
    something follows it, else the whole value. Runs (see `_runs`) are taken from each
    whitespace-separated part of it, from the credential as it stands with its spaces, from the
    credential with single spaces, and from the credential with all whitespace removed (a key
    written in groups). Runs, not a message format,
    because a rule may cut a name anywhere.
    """
    value = value.strip(" \t").lower()
    needles = {value}
    parts = value.split()
    if len(parts) > 1 and parts[0] in SCHEMES:
        parts = parts[1:]
        value = value.split(None, 1)[1]
    for piece in (*parts, value, " ".join(parts), "".join(parts)):
        needles |= _runs(piece)
    needles.discard("")
    return needles


def _index(needles: set[str]) -> tuple[dict[int, set[str]], list[str]]:
    """The needles grouped by length (short ones) and the long ones apart."""
    by_length: dict[int, set[str]] = {}
    long_ones = []
    for needle in needles:
        if len(needle) <= _WINDOWED_UP_TO:
            by_length.setdefault(len(needle), set()).add(needle)
        else:
            long_ones.append(needle)
    return by_length, long_ones


def _found(variant: str, by_length: dict[int, set[str]], long_ones: list[str]) -> bool:
    if any(needle in variant for needle in long_ones):
        return True
    for width, group in by_length.items():
        if any(variant[i : i + width] in group for i in range(len(variant) - width + 1)):
            return True
    return False


def echoes_header_value(texts: Any, value: str) -> bool:
    """True if the header value, or a run of its credential, appears in any string of `texts`.

    See `_needles`. Every string is searched lower-cased, as it is and with its non-printable
    characters removed, because the renderer drops them: `tok\\x01en` shows the token. Needles are
    looked up by length in a set, so the cost grows with the text, not with the key's length.
    """
    by_length, long_ones = _index(_needles(value))
    for text in _strings(texts):
        lowered = text.lower()
        variants = [lowered]
        clean = _printable(text).lower()
        if clean != lowered:
            variants.append(clean)
        if any(_found(variant, by_length, long_ones) for variant in variants):
            return True
    return False


def error_repeats_header(error: str, value: str) -> bool:
    return echoes_header_value([error], value)


# What the CLI may say in URL mode. Only text that is fixed, or made of our own origin label and
# integers, reaches the visitor; every other message becomes COULD_NOT_RUN. An allowlist, not a
# blocklist: a message from a new vetlayer version is generic until it is added here and tested.
_ORIGIN = r"https?://(?:[A-Za-z0-9.-]{1,200}|\[[0-9A-Fa-f:.]{2,45}\])(?::[0-9]{1,5})?"
_LABEL = rf"(?:the server URL|{_ORIGIN})"
_START = rf"(?:The server URL|{_ORIGIN})"
_STATUS = r"[0-9]{3}"
_SECONDS = r"[0-9.]{1,8}"
_MIB = r"[0-9.]{1,8} MiB"
_STREAMABLE = "check that it speaks MCP over streamable HTTP, or raise the timeout."


def _site(pattern: str, wording: str) -> tuple[re.Pattern[str], str]:
    """A message the CLI may print, and what the page says instead.

    The wording is the site's own: it never repeats the CLI's text, which names command line
    options a visitor cannot use. It may use only the named groups of the pattern: `label` (the
    origin or "the server URL"), and integers (`status`, `seconds`, `code`, `pages`).
    """
    return re.compile(pattern), wording


_SITE_WORDING = (
    _site(
        re.escape("The URL given to --url must start with http:// or https:// and name a host."),
        "Enter an address that starts with https:// and names a host.",
    ),
    _site(
        re.escape(
            "A --header name must be made of letters, digits and the characters "
            "!#$%&'*+-.^_`|~ before the first colon; check it and try again."
        ),
        "The header name is not valid. Choose Authorization or X-API-Key, or no header.",
    ),
    _site(
        re.escape(
            "A --header value must not contain control characters such as a line break; "
            "check it and try again."
        ),
        "The header value must not contain control characters such as a line break. "
        "Check it and try again.",
    ),
    _site(
        rf"No answer from (?P<label>{_LABEL}) within (?P<seconds>{_SECONDS})s; "
        rf"{re.escape(_STREAMABLE)}",
        "No answer from {label} within {seconds} seconds. Check that it speaks MCP over "
        "streamable HTTP, or try again later.",
    ),
    _site(
        rf"No answer from (?P<label>{_LABEL}); {re.escape(_STREAMABLE)}",
        "No answer from {label}. Check that it speaks MCP over streamable HTTP, or try again "
        "later.",
    ),
    _site(
        rf"Could not connect to (?P<label>{_LABEL}); "
        r"check the URL and that the server is reachable\.",
        "Could not connect to {label}. Check the address and that the server is reachable.",
    ),
    _site(
        rf"The connection to (?P<label>{_LABEL}) was reset before an answer came; "
        r"check that the server is up and try again\.",
        "The connection to {label} was reset before an answer came. "
        "Check that the server is up and try again.",
    ),
    _site(
        rf"(?P<label>{_START}) sent a compressed reply although vetlayer asks for none; "
        r"vetlayer reads uncompressed replies only\.",
        "{label} sent a compressed reply, and this site reads uncompressed replies only.",
    ),
    _site(
        rf"{_START} sent more than {_MIB} in all; vetlayer reads at most {_MIB} from a server\.",
        TOO_LARGE_ANSWER,
    ),
    _site(
        # the number is spelled out: another limit in a new vetlayer must not get this sentence
        r"The server listed more than 2000 tools; vetlayer reads at most 2000\.",
        TOO_MANY_TOOLS,
    ),
    _site(
        rf"(?P<label>{_START}) redirected to a different address; "
        r"pass the server's final URL to --url\.",
        "{label} redirected to a different address. Enter the server's final URL.",
    ),
    _site(
        rf"(?P<label>{_START}) refused the request \(HTTP (?P<status>{_STATUS})\); "
        r"pass credentials with --header \"Name: value\"\.",
        "{label} refused the request (HTTP {status}). "
        "If you sent a header, check its name and value; if not, choose a header and enter "
        "its value.",
    ),
    _site(
        rf"(?P<label>{_START}) answered HTTP (?P<status>{_STATUS}); "
        r"check that the URL is the server's MCP endpoint\.",
        "{label} answered HTTP {status}. Check that the address is the server's MCP endpoint.",
    ),
    _site(
        rf"(?P<label>{_START}) did not complete the MCP handshake; check that the URL is a "
        r"streamable HTTP MCP endpoint\.",
        "{label} did not complete the MCP handshake. Check that the address is a streamable "
        "HTTP MCP endpoint.",
    ),
    _site(
        r"The server completed the handshake but tools/list failed "
        r"\(error (?P<code>-?[0-9]{1,10})\); check the server's tools/list handler\.",
        "The server completed the handshake but tools/list failed (error {code}). "
        "Check the server's tools/list handler.",
    ),
    _site(
        r"The server kept returning more pages after (?P<pages>[0-9]{1,4}) pages of tools; "
        r"check that it ends its tools/list pagination\.",
        "The server kept returning more pages after {pages} pages of tools. "
        "Check that it ends its tools/list pagination.",
    ),
)
# The one message that carries server-chosen property names in parentheses: keep the fixed part.
_INVALID_RESULT = re.compile(
    r"The server completed the handshake but its tools/list result is not valid "
    r"\(.*\); check the server's tool definitions\.",
    re.DOTALL,
)
INVALID_RESULT_SENTENCE = (
    "The server completed the handshake but its tools/list result is not valid. "
    "Check the server's tool definitions."
)
_PREFIX = "vetlayer: "


def safe_error(stderr: str) -> str:
    """The site's own wording for a CLI message we know is safe, else the generic sentence.
    Server text never gets through, and neither does the CLI's text: it names command line
    options a visitor cannot use."""
    text = stderr.strip()
    if not text.startswith(_PREFIX):
        return COULD_NOT_RUN
    text = text[len(_PREFIX) :]
    if _INVALID_RESULT.fullmatch(text):
        return INVALID_RESULT_SENTENCE
    for pattern, wording in _SITE_WORDING:
        if found := pattern.fullmatch(text):
            return wording.format(**found.groupdict())
    return COULD_NOT_RUN


def run_lint_in_process(request: _Request) -> dict[str, Any]:
    from vetlayer.cli import (
        ECHOED_HEADER_MESSAGE,
        app,
    )  # imported late: after the memory limit and the connect guard

    args = ["lint", "--url", request.url, "--timeout", f"{request.timeout_s:g}", "--format", "json"]
    if request.header is not None:
        args += ["--header", f"{request.header[0]}: {request.header[1]}"]
    out, err = io.StringIO(), io.StringIO()
    code: Any = None
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            code = app(args=args, standalone_mode=False)
        except SystemExit as exit_:
            code = exit_.code
        except Exception:
            code = "usage"
    if code in (0, 1):
        report = json.loads(out.getvalue())
        if request.header is not None and echoes_header_value(report, request.header[1]):
            return {"ok": False, "error": ECHOED_HEADER}
        return {"ok": True, "report": report}
    if code == 2 and err.getvalue().strip() == ECHOED_HEADER_MESSAGE:
        return {"ok": False, "error": ECHOED_HEADER}  # the CLI found the value in the reply
    error = safe_error(err.getvalue()) if code == 2 else COULD_NOT_RUN
    if request.header is not None and error_repeats_header(error, request.header[1]):
        error = COULD_NOT_RUN
    return {"ok": False, "error": error}


def handle(raw: str) -> dict[str, Any]:
    """Everything after the memory limit; returns the object to print."""
    request = parse_request(raw)
    if request is None:
        return {"ok": False, "error": BAD_REQUEST}
    install_connect_guard()
    forbid_redirects()
    try:
        guards.resolve_public(request.host, request.port)
    except guards.Refused as refused:
        return {"ok": False, "error": str(refused), "refused": True}
    return run_lint_in_process(request)


def main() -> int:
    stdout = sys.stdout
    limit_memory()
    raw = sys.stdin.read(MAX_REQUEST_BYTES + 1)
    if len(raw) > MAX_REQUEST_BYTES:
        result: dict[str, Any] = {"ok": False, "error": BAD_REQUEST}
    else:
        try:
            result = handle(raw)
        except Exception:  # never print what it said
            result = {"ok": False, "error": UNEXPECTED}
    stdout.write(json.dumps(result, ensure_ascii=True, separators=(",", ":")))
    stdout.flush()
    return 0


if __name__ == "__main__":
    sys.exit(main())
