"""Guards on the URL a visitor gives: parsing, and a public-address check before connecting.

Every refusal is a `Refused` with a fixed sentence. None of them contains any input, because
the input may hold a credential.
"""

import ipaddress
import re
import socket
from collections.abc import Callable, Sequence
from dataclasses import dataclass

import httpx2
import idna

MAX_URL_LENGTH = 2048
MAX_HOST_LENGTH = 253
MAX_LABEL_LENGTH = 63

URL_EMPTY = "Enter the URL of an MCP server."
URL_TOO_LONG = "That URL is too long."
URL_NON_ASCII = "Use the ASCII form of the URL; write an international host name in punycode."
URL_BAD_CHARS = "That URL contains a space or a control character."
URL_BACKSLASH = "That URL contains a backslash."
URL_SCHEME = "The URL must start with https://."
URL_USERINFO = "Do not put a user name or password in the URL."
URL_HOST = "That URL has no usable host name."
URL_PORT = "That URL has an invalid port."
URL_MISMATCH = "That URL could not be read unambiguously."
RESOLVE_FAILED = "The host name could not be looked up."
RESOLVE_NO_ADDRESS = "The host name has no address."
ADDRESS_NOT_PUBLIC = "That host does not have a public internet address."

HOST_CHARS = re.compile(r"[a-z0-9.-]+")
HEX_LABEL = re.compile(r"0x[0-9a-f]*")

# Cloud metadata endpoints. 168.63.129.16 is a public address, so it needs this list.
METADATA_ADDRESSES: tuple[str, ...] = (
    "169.254.169.254",
    "169.254.170.2",
    "fd00:ec2::254",
    "100.100.100.200",
    "192.0.0.192",
    "168.63.129.16",
)
_METADATA = frozenset(ipaddress.ip_address(a) for a in METADATA_ADDRESSES)

# IPv6 ranges that embed an IPv4 address (or are otherwise translation ranges): refused whatever
# they embed. ::/96 covers "::" itself, loopback and the deprecated IPv4-compatible form.
_EMBEDDING_NETWORKS = tuple(
    ipaddress.ip_network(n)
    for n in (
        "::/96",
        "::ffff:0:0/96",
        "64:ff9b::/96",
        "64:ff9b:1::/48",
        "2002::/16",
        "2001::/32",
    )
)


class Refused(Exception):
    """The visitor's input was refused. The message is a fixed sentence, safe to show."""


@dataclass(frozen=True)
class Target:
    url: str
    host: str
    port: int


def _ends_in_number(host: str) -> bool:
    """True for hosts a resolver may read as a number (2130706433, 0x7f.1, 127.1), unless the
    host is a plain dotted-quad IPv4 address."""
    try:
        ipaddress.IPv4Address(host)
        return False
    except ValueError:
        pass
    last = host.rsplit(".", 1)[-1]
    return last.isascii() and (last.isdigit() or HEX_LABEL.fullmatch(last.lower()) is not None)


def _valid_hostname(host: str) -> bool:
    if not (0 < len(host) <= MAX_HOST_LENGTH) or not HOST_CHARS.fullmatch(host):
        return False
    labels = host.split(".")
    if any(not (0 < len(label) <= MAX_LABEL_LENGTH) for label in labels):
        return False
    if any(label.startswith("-") or label.endswith("-") for label in labels):
        return False
    if any(label.startswith("xn--") for label in labels):
        # httpx2 runs the idna library on these when it connects; refuse what it would reject.
        try:
            idna.decode(host)
        except idna.IDNAError:
            return False
    return not _ends_in_number(host)


def _parse_port(text: str) -> int:
    if not (text.isascii() and text.isdigit() and len(text) <= 5):
        raise Refused(URL_PORT)
    port = int(text)
    if not 1 <= port <= 65535:
        raise Refused(URL_PORT)
    return port


def _split_authority(authority: str) -> tuple[str, str | None]:
    """The host as it should be used and the explicit port text (None when absent)."""
    if authority.startswith("["):
        close = authority.find("]")
        if close == -1:
            raise Refused(URL_HOST)
        inner, tail = authority[1:close], authority[close + 1 :]
        if "%" in inner or ":" not in inner:
            raise Refused(URL_HOST)
        try:
            host = ipaddress.IPv6Address(inner).compressed
        except ValueError:
            host = None
        if host is None:  # raised here, outside the except block, so no __context__ keeps `inner`
            raise Refused(URL_HOST)
        if tail == "":
            return host, None
        if tail.startswith(":"):
            return host, tail[1:]
        raise Refused(URL_HOST)
    if authority.count(":") > 1:
        raise Refused(URL_HOST)
    host, sep, port = authority.partition(":")
    host = host.lower()
    if not _valid_hostname(host):
        raise Refused(URL_HOST)
    return host, (port if sep else None)


def _effective_host(host: str) -> str:
    try:
        return ipaddress.ip_address(host).compressed
    except ValueError:
        return host.lower()


def parse_target(text: str) -> Target:
    """Parse the URL a visitor typed. Strict: anything odd is refused, nothing is repaired."""
    text = text.strip()
    if not text:
        raise Refused(URL_EMPTY)
    if len(text) > MAX_URL_LENGTH:
        raise Refused(URL_TOO_LONG)
    if not text.isascii():
        raise Refused(URL_NON_ASCII)
    if any(ord(c) <= 0x20 or ord(c) == 0x7F for c in text):
        raise Refused(URL_BAD_CHARS)
    if "\\" in text:
        raise Refused(URL_BACKSLASH)
    if text[:8].lower() != "https://":
        raise Refused(URL_SCHEME)

    rest = text[8:].split("#", 1)[0]
    end = next((i for i, c in enumerate(rest) if c in "/?"), len(rest))
    authority, tail = rest[:end], rest[end:]
    if "@" in authority:
        raise Refused(URL_USERINFO)
    host, port_text = _split_authority(authority)
    port = 443 if port_text is None else _parse_port(port_text)

    shown_host = f"[{host}]" if ":" in host else host
    shown_port = "" if port_text is None else f":{port}"
    url = f"https://{shown_host}{shown_port}{tail}"
    target = Target(url=url, host=host, port=port)

    # The host we checked must be the host an HTTP client will connect to.
    try:
        parsed = httpx2.URL(url)
        parsed.host  # noqa: B018  (decodes xn-- labels; raises what a connection would raise)
        same = (
            parsed.scheme == "https"
            and not parsed.userinfo
            and _effective_host(parsed.raw_host.decode("ascii")) == _effective_host(host)
            and (parsed.port or 443) == port
        )
    except (httpx2.InvalidURL, ValueError, AttributeError):
        same = False  # the Refused below is raised outside this block, so it chains nothing
    if not same:
        raise Refused(URL_MISMATCH)
    return target


BADGE_CHARS = re.compile(r"[A-Za-z0-9.:\[\]-]+")


def parse_badge_host(text: str) -> str:
    """The host as /lint stores it, from a bare host in a badge address; Refused for anything else.

    Only a host name, an IPv4 address or an IPv6 address (with or without brackets) is accepted:
    no port, user name, path, query, fragment or space. The checks themselves are parse_target's,
    so a host is accepted here exactly when /lint would accept it on port 443 and store it.
    """
    if not BADGE_CHARS.fullmatch(text) or len(text) > MAX_HOST_LENGTH + 2:
        raise Refused(URL_HOST)
    if text.startswith("["):
        if not text.endswith("]"):
            raise Refused(URL_HOST)
        authority = text
    elif text.count(":") >= 2:
        authority = f"[{text}]"
    elif ":" in text:
        raise Refused(URL_PORT)
    else:
        authority = text
    target = parse_target(f"https://{authority}")
    shown = f"[{target.host}]" if ":" in target.host else target.host
    if target.url != f"https://{shown}" or target.port != 443:
        raise Refused(URL_MISMATCH)
    return target.host


def is_public_address(text: str) -> bool:
    """True only for a global unicast address. Fails closed on anything unparseable."""
    if not isinstance(text, str) or "%" in text:
        return False
    try:
        ip = ipaddress.ip_address(text)
    except ValueError:
        return False
    if ip in _METADATA:
        return False
    if isinstance(ip, ipaddress.IPv6Address):
        if any(ip in network for network in _EMBEDDING_NETWORKS):
            return False
    if isinstance(ip, ipaddress.IPv6Address) and ip.is_site_local:
        return False  # fec0::/10, deprecated but not marked private by the standard library
    return ip.is_global and not (ip.is_multicast or ip.is_reserved or ip.is_unspecified)


Resolver = Callable[[str, int], Sequence[tuple]]


def _getaddrinfo(host: str, port: int) -> Sequence[tuple]:
    return socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)


def resolve_public(host: str, port: int, *, resolver: Resolver | None = None) -> list[str]:
    """Resolve `host` and return its addresses, all of which must be public.

    One non-public address refuses the whole host; the caller never picks a good one out of a
    mixed answer. An IP literal is checked without a lookup.

    This function is synchronous and has no deadline of its own: a lookup against a dead
    nameserver can block for a long time. The caller owns the deadline and must call this from a
    process that can be killed when it passes, never from the web process.
    """
    if not isinstance(port, int) or isinstance(port, bool) or not 1 <= port <= 65535:
        raise Refused(URL_PORT)
    try:
        literal = ipaddress.ip_address(host) if isinstance(host, str) and "%" not in host else None
    except ValueError:
        literal = None
    if literal is not None:
        if not is_public_address(host):
            raise Refused(ADDRESS_NOT_PUBLIC)
        return [literal.compressed]
    if not isinstance(host, str) or not _valid_hostname(host):
        raise Refused(URL_HOST)

    infos: Sequence[tuple] | None
    try:
        infos = (resolver or _getaddrinfo)(host, port)
    except Exception:
        infos = None
    if infos is None:  # raised outside the except block: no __context__ holding the lookup error
        raise Refused(RESOLVE_FAILED)
    addresses: list[str] = []
    for info in infos:
        address = str(info[4][0])
        if address not in addresses:
            addresses.append(address)
    if not addresses:
        raise Refused(RESOLVE_NO_ADDRESS)
    if not all(is_public_address(a) for a in addresses):
        raise Refused(ADDRESS_NOT_PUBLIC)
    return addresses
