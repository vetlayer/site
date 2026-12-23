"""Guards on the URL a visitor gives. Every refusal path is tested before the happy path."""

import ipaddress
import socket

import pytest

from vetlayer_site import guards
from vetlayer_site.guards import (
    METADATA_ADDRESSES,
    Refused,
    Target,
    is_public_address,
    parse_target,
    resolve_public,
)

CANARY = "hunter2"


def assert_no_chained_exception(error: BaseException) -> None:
    """`from None` hides the cause but keeps __context__, which can hold the input."""
    assert error.__cause__ is None
    assert error.__context__ is None


# ---------------------------------------------------------------- parse_target: refusals

A = "a" * 63

REFUSALS = [
    # (input, expected message)
    ("", guards.URL_EMPTY),
    ("   ", guards.URL_EMPTY),
    ("\t\n", guards.URL_EMPTY),
    ("https://a.com/" + "x" * 2040, guards.URL_TOO_LONG),
    ("https://a.com/ " + CANARY, guards.URL_BAD_CHARS),
    ("https://a.com/a\tb", guards.URL_BAD_CHARS),
    ("https://a.com/a\nb", guards.URL_BAD_CHARS),
    ("https://a.com/a\rb", guards.URL_BAD_CHARS),
    ("https://a.com/\x00", guards.URL_BAD_CHARS),
    ("https://a.com/\x1b[0m", guards.URL_BAD_CHARS),
    ("https://a.com/\x7f", guards.URL_BAD_CHARS),
    ("https://b\u00fccher.example/", guards.URL_NON_ASCII),
    ("https://a.com/\u00e9", guards.URL_NON_ASCII),
    ("https://\uff41.com/", guards.URL_NON_ASCII),
    ("https://a.com/\u00a0x", guards.URL_NON_ASCII),
    ("https://a.com/\u2003x", guards.URL_NON_ASCII),
    ("https://a.com/\u202ex", guards.URL_NON_ASCII),
    ("https://a.com\\@evil.com/", guards.URL_BACKSLASH),
    ("https://a.com/a\\b", guards.URL_BACKSLASH),
    ("https:\\\\a.com/", guards.URL_BACKSLASH),
    ("http://a.com/", guards.URL_SCHEME),
    ("HTTP://a.com/", guards.URL_SCHEME),
    ("ftp://a.com/", guards.URL_SCHEME),
    ("file:///etc/passwd", guards.URL_SCHEME),
    ("javascript:alert(1)", guards.URL_SCHEME),
    ("gopher://a.com/", guards.URL_SCHEME),
    ("//a.com/", guards.URL_SCHEME),
    ("a.com", guards.URL_SCHEME),
    ("a.com/mcp", guards.URL_SCHEME),
    ("https:a.com", guards.URL_SCHEME),
    ("https:/a.com", guards.URL_SCHEME),
    ("httpss://a.com", guards.URL_SCHEME),
    ("xhttps://a.com", guards.URL_SCHEME),
    ("https://user@a.com/", guards.URL_USERINFO),
    ("https://user:" + CANARY + "@a.com/", guards.URL_USERINFO),
    ("https://:@a.com/", guards.URL_USERINFO),
    ("https://@a.com/", guards.URL_USERINFO),
    ("https://a.com:" + CANARY + "@b.com/", guards.URL_USERINFO),
    ("https://a.com@evil.com:443@x.com/", guards.URL_USERINFO),
    ("https://[::1]@a.com/", guards.URL_USERINFO),
    ("https:///path", guards.URL_HOST),
    ("https://", guards.URL_HOST),
    ("https://:443/", guards.URL_HOST),
    ("https://?x=1", guards.URL_HOST),
    ("https://#frag", guards.URL_HOST),
    ("https://a_b.com/", guards.URL_HOST),
    ("https://a..com/", guards.URL_HOST),
    ("https://.a.com/", guards.URL_HOST),
    ("https://a.com./", guards.URL_HOST),
    ("https://exa$mple.com/", guards.URL_HOST),
    ("https://a.com%2fevil/", guards.URL_HOST),
    ("https://a%2ecom/", guards.URL_HOST),
    ("https://*.a.com/", guards.URL_HOST),
    ("https://::1/", guards.URL_HOST),
    ("https://a.com:443:443/", guards.URL_HOST),
    ("https://[::1/", guards.URL_HOST),
    ("https://[::1]x/", guards.URL_HOST),
    ("https://[]/", guards.URL_HOST),
    ("https://[zzz]/", guards.URL_HOST),
    ("https://[::1%25eth0]/", guards.URL_HOST),
    ("https://[fe80::1%eth0]/", guards.URL_HOST),
    ("https://[::1%]/", guards.URL_HOST),
    ("https://[::1::2]/", guards.URL_HOST),
    ("https://[g::1]/", guards.URL_HOST),
    ("https://[1:2:3]/", guards.URL_HOST),
    ("https://[1.2.3.4]/", guards.URL_HOST),
    ("https://" + "a" * 64 + ".com/", guards.URL_HOST),
    ("https://" + ".".join(["a" * 50] * 6) + "/", guards.URL_HOST),
    ("https://" + ".".join([A, A, A, "a" * 62]) + "/", guards.URL_HOST),
    # numeric-looking hosts (decimal, hex, short dotted forms) are refused before any lookup
    ("https://2130706433/", guards.URL_HOST),
    ("https://0x7f.1/", guards.URL_HOST),
    ("https://0x7f000001/", guards.URL_HOST),
    ("https://127.1/", guards.URL_HOST),
    ("https://1.2.3/", guards.URL_HOST),
    ("https://1.2.3.4.5/", guards.URL_HOST),
    ("https://01.2.3.4/", guards.URL_HOST),
    ("https://a.123/", guards.URL_HOST),
    ("https://a.0x7f/", guards.URL_HOST),
    ("https://256.1.1.1/", guards.URL_HOST),
    # labels that start or end with a hyphen, and xn-- labels the idna library rejects
    ("https://-a.com/", guards.URL_HOST),
    ("https://a-.com/", guards.URL_HOST),
    ("https://a.-b.com/", guards.URL_HOST),
    ("https://a.b-.com/", guards.URL_HOST),
    ("https://-xn--a/", guards.URL_HOST),
    ("https://-/", guards.URL_HOST),
    ("https://xn--a-/", guards.URL_HOST),
    ("https://xn--/", guards.URL_HOST),
    ("https://xn--a/", guards.URL_HOST),
    ("https://xn--zz/", guards.URL_HOST),
    ("https://xn---a/", guards.URL_HOST),
    ("https://xn--a.com/", guards.URL_HOST),
    ("https://a.xn--zz.com/", guards.URL_HOST),
    ("https://a.com:0/", guards.URL_PORT),
    ("https://a.com:65536/", guards.URL_PORT),
    ("https://a.com:99999/", guards.URL_PORT),
    ("https://a.com:100000/", guards.URL_PORT),
    ("https://a.com:abc/", guards.URL_PORT),
    ("https://a.com:/", guards.URL_PORT),
    ("https://a.com:-1/", guards.URL_PORT),
    ("https://a.com:+443/", guards.URL_PORT),
    ("https://a.com:4_3/", guards.URL_PORT),
    ("https://a.com:0x1bb/", guards.URL_PORT),
    ("https://[::1]:0/", guards.URL_PORT),
    ("https://[::1]:/", guards.URL_PORT),
    ("https://[::1]:70000/", guards.URL_PORT),
    ("https://[::1]443/", guards.URL_HOST),
]


@pytest.mark.parametrize(("text", "message"), REFUSALS)
def test_parse_target_refuses(text, message):
    with pytest.raises(Refused) as exc:
        parse_target(text)
    assert str(exc.value) == message
    assert not text.strip() or text.strip() not in str(exc.value)
    assert CANARY not in str(exc.value)
    assert_no_chained_exception(exc.value)


def test_refusal_messages_are_fixed_sentences_without_input():
    messages = [
        getattr(guards, name)
        for name in dir(guards)
        if name.startswith(("URL_", "RESOLVE_", "ADDRESS_"))
    ]
    assert len(messages) >= 12
    for message in messages:
        assert message.endswith(".") and "{" not in message and "%" not in message


def test_non_ascii_message_mentions_punycode():
    assert "punycode" in guards.URL_NON_ASCII.lower()


def test_exactly_2049_characters_is_refused_and_2048_is_not():
    base = "https://a.com/"
    parse_target(base + "x" * (2048 - len(base)))
    with pytest.raises(Refused):
        parse_target(base + "x" * (2049 - len(base)))


def fake_url(monkeypatch, **override):
    real = guards.httpx2.URL

    class Fake:
        def __init__(self, text):
            u = real(text)
            self.host = override.get("host", u.host)
            self.raw_host = self.host.encode("ascii")
            self.port = override.get("port", u.port)
            self.scheme = override.get("scheme", u.scheme)
            self.userinfo = override.get("userinfo", u.userinfo)

    monkeypatch.setattr(guards.httpx2, "URL", Fake)


@pytest.mark.parametrize(
    "override",
    [
        {"host": "evil.example"},
        {"port": 8443},
        {"port": 80},
        {"scheme": "http"},
        {"userinfo": b"user"},
    ],
)
def test_httpx2_disagreement_is_refused(monkeypatch, override):
    fake_url(monkeypatch, **override)
    with pytest.raises(Refused) as exc:
        parse_target("https://a.com/mcp")
    assert str(exc.value) == guards.URL_MISMATCH
    assert_no_chained_exception(exc.value)


def test_httpx2_agreement_passes_through_the_fake(monkeypatch):
    fake_url(monkeypatch)
    assert parse_target("https://a.com/mcp").host == "a.com"


def test_httpx2_rejecting_the_url_is_a_refusal(monkeypatch):
    def boom(text):
        raise guards.httpx2.InvalidURL("nope")

    monkeypatch.setattr(guards.httpx2, "URL", boom)
    with pytest.raises(Refused) as exc:
        parse_target("https://a.com/mcp")
    assert str(exc.value) == guards.URL_MISMATCH
    assert_no_chained_exception(exc.value)


# ---------------------------------------------------------------- parse_target: happy path


def test_target_is_frozen():
    target = parse_target("https://a.com/")
    with pytest.raises(AttributeError):
        target.host = "b.com"  # type: ignore[misc]


@pytest.mark.parametrize(
    ("text", "url", "host", "port"),
    [
        ("https://a.com/mcp", "https://a.com/mcp", "a.com", 443),
        ("  https://a.com/mcp \n", "https://a.com/mcp", "a.com", 443),
        ("https://Example.COM/Path?q=1#frag", "https://example.com/Path?q=1", "example.com", 443),
        ("HTTPS://A.com/x", "https://a.com/x", "a.com", 443),
        ("https://a.com", "https://a.com", "a.com", 443),
        ("https://a.com?x=1", "https://a.com?x=1", "a.com", 443),
        ("https://a.com/p#f#g", "https://a.com/p", "a.com", 443),
        ("https://a.com#@evil.com", "https://a.com", "a.com", 443),
        ("https://a.com/x@y", "https://a.com/x@y", "a.com", 443),
        ("https://a.com/?next=https://b.com", "https://a.com/?next=https://b.com", "a.com", 443),
        ("https://a.com:443/", "https://a.com:443/", "a.com", 443),
        ("https://a.com:8443/x", "https://a.com:8443/x", "a.com", 8443),
        ("https://a.com:65535/", "https://a.com:65535/", "a.com", 65535),
        ("https://a.com:1/", "https://a.com:1/", "a.com", 1),
        (
            "https://xn--bcher-kva.example/",
            "https://xn--bcher-kva.example/",
            "xn--bcher-kva.example",
            443,
        ),
        ("https://a-b.c-d.example/", "https://a-b.c-d.example/", "a-b.c-d.example", 443),
        ("https://1.1.1.1/", "https://1.1.1.1/", "1.1.1.1", 443),
        ("https://127.0.0.1:8080/", "https://127.0.0.1:8080/", "127.0.0.1", 8080),
        (
            "https://[2606:4700:4700::1111]/",
            "https://[2606:4700:4700::1111]/",
            "2606:4700:4700::1111",
            443,
        ),
        (
            "https://[2606:4700:4700:0:0:0:0:1111]:8443/mcp",
            "https://[2606:4700:4700::1111]:8443/mcp",
            "2606:4700:4700::1111",
            8443,
        ),
        (
            "https://[2606:4700:4700::1111]:8443/mcp",
            "https://[2606:4700:4700::1111]:8443/mcp",
            "2606:4700:4700::1111",
            8443,
        ),
        ("https://[::1]/", "https://[::1]/", "::1", 443),
        ("https://[2001:DB8::A]/", "https://[2001:db8::a]/", "2001:db8::a", 443),
    ],
)
def test_parse_target_accepts(text, url, host, port):
    assert parse_target(text) == Target(url=url, host=host, port=port)


def test_parse_target_accepts_a_253_character_host():
    host = ".".join([A, A, A, "a" * 61])
    assert len(host) == 253
    assert parse_target(f"https://{host}/").host == host


def test_parse_target_does_not_judge_addresses():
    # Whether an address is public is decided later, by resolve_public.
    assert parse_target("https://10.0.0.1/").host == "10.0.0.1"


# ---------------------------------------------------------------- is_public_address

# (cidr, public just below, public just above): True means the neighbour must be public,
# False means it sits in another refused range.
REFUSED_RANGES = [
    ("0.0.0.0/8", None, True),
    ("10.0.0.0/8", True, True),
    ("100.64.0.0/10", True, True),
    ("127.0.0.0/8", True, True),
    ("169.254.0.0/16", True, True),
    ("172.16.0.0/12", True, True),
    ("192.0.0.0/24", True, True),
    ("192.0.2.0/24", True, True),
    ("192.168.0.0/16", True, True),
    ("198.18.0.0/15", True, True),
    ("198.51.100.0/24", True, True),
    ("203.0.113.0/24", True, True),
    ("224.0.0.0/4", True, False),
    ("240.0.0.0/4", False, None),
    ("::/96", None, False),
    ("::ffff:0:0/96", False, False),
    ("64:ff9b::/96", False, False),
    ("64:ff9b:1::/48", False, False),
    ("100::/64", False, False),
    ("2001::/32", True, False),
    ("2001:db8::/32", True, True),
    ("2002::/16", True, True),
    ("fc00::/7", False, False),
    ("fe80::/10", False, False),
    ("fec0::/10", False, False),
    ("ff00::/8", False, None),
]


def range_cases():
    for cidr, _below, _above in REFUSED_RANGES:
        net = ipaddress.ip_network(cidr)
        for label, ip in [
            ("first", net[0]),
            ("middle", net[net.num_addresses // 2]),
            ("last", net[-1]),
        ]:
            yield pytest.param(str(ip), id=f"{cidr}-{label}")


@pytest.mark.parametrize("text", list(range_cases()))
def test_refused_ranges_first_middle_last(text):
    assert is_public_address(text) is False


@pytest.mark.parametrize(("cidr", "below", "above"), REFUSED_RANGES)
def test_neighbours_just_outside_ranges(cidr, below, above):
    net = ipaddress.ip_network(cidr)
    if below is not None:
        assert is_public_address(str(net[0] - 1)) is below
    if above is not None:
        assert is_public_address(str(net[-1] + 1)) is above


@pytest.mark.parametrize(
    "text",
    [
        "::ffff:8.8.8.8",
        "::ffff:808:808",
        "::ffff:0:8.8.8.8",
        "::8.8.8.8",
        "::808:808",
        "2002:808:808::",
        "2002:808:808::1",
        "2001:0:808:808::1",
        "2001:0:4136:e378:8000:63bf:3fff:fdd2",
        "64:ff9b::808:808",
        "64:ff9b::8.8.8.8",
        "64:ff9b:1::808:808",
        "64:ff9b:1:0:0:0:808:808",
    ],
)
def test_embedded_ipv4_forms_are_refused_whatever_they_embed(text):
    assert is_public_address(text) is False


@pytest.mark.parametrize("text", METADATA_ADDRESSES)
def test_metadata_addresses_are_refused(text):
    assert is_public_address(text) is False


def test_metadata_tuple_is_exactly_the_named_addresses():
    assert METADATA_ADDRESSES == (
        "169.254.169.254",
        "169.254.170.2",
        "fd00:ec2::254",
        "100.100.100.200",
        "192.0.0.192",
        "168.63.129.16",
    )


def test_azure_wireserver_is_public_by_the_standard_library_so_it_needs_the_list():
    assert ipaddress.ip_address("168.63.129.16").is_global
    assert is_public_address("168.63.129.16") is False
    assert is_public_address("168.63.129.15") is True
    assert is_public_address("168.63.129.17") is True


@pytest.mark.parametrize(
    "text",
    [
        "",
        " ",
        "abc",
        "example.com",
        "1.2.3",
        "1.2.3.4.5",
        "1.2.3.4 ",
        " 1.2.3.4",
        "01.2.3.4",
        "256.1.1.1",
        "0x7f.1",
        "0x7f000001",
        "2130706433",
        "127.1",
        "[2606:4700:4700::1111]",
        "2606:4700:4700::1111%eth0",
        "fe80::1%eth0",
        "2606:4700:4700::1111%1",
        "8.8.8.8%eth0",
        "8.8.8.8\n",
        "8.8.8.8/32",
        "8.8.8.8:443",
        "\u0661.1.1.1",
        "::g",
        None,
        8888,
    ],
)
def test_unparseable_input_fails_closed(text):
    assert is_public_address(text) is False  # type: ignore[arg-type]


@pytest.mark.parametrize(
    "text",
    [
        "1.1.1.1",
        "8.8.8.8",
        "9.255.255.255",
        "11.0.0.0",
        "2606:4700:4700::1111",
        "2a00:1450:4001::1",
    ],
)
def test_public_addresses_are_allowed(text):
    assert is_public_address(text) is True


# ---------------------------------------------------------------- resolve_public


def gai(*addresses, family=socket.AF_INET):
    """What socket.getaddrinfo returns for these addresses."""
    return [(family, socket.SOCK_STREAM, 6, "", (a, 443)) for a in addresses]


def resolver_returning(result):
    def resolver(host, port):
        return result

    return resolver


def resolver_raising(error):
    def resolver(host, port):
        raise error

    return resolver


def never_called(host, port):
    raise AssertionError("the resolver must not be called")


@pytest.mark.parametrize(
    ("resolver", "message"),
    [
        (resolver_returning([]), guards.RESOLVE_NO_ADDRESS),
        (resolver_raising(socket.gaierror(-2, "Name or service not known")), guards.RESOLVE_FAILED),
        (resolver_raising(OSError("boom " + CANARY)), guards.RESOLVE_FAILED),
        (resolver_raising(UnicodeError("label empty")), guards.RESOLVE_FAILED),
        (resolver_raising(RuntimeError(CANARY)), guards.RESOLVE_FAILED),
        (resolver_returning(gai("127.0.0.1")), guards.ADDRESS_NOT_PUBLIC),
        (resolver_returning(gai("10.0.0.5")), guards.ADDRESS_NOT_PUBLIC),
        (resolver_returning(gai("169.254.169.254")), guards.ADDRESS_NOT_PUBLIC),
        (resolver_returning(gai("168.63.129.16")), guards.ADDRESS_NOT_PUBLIC),
        (resolver_returning(gai("::1", family=socket.AF_INET6)), guards.ADDRESS_NOT_PUBLIC),
        (
            resolver_returning(gai("::ffff:8.8.8.8", family=socket.AF_INET6)),
            guards.ADDRESS_NOT_PUBLIC,
        ),
        (
            resolver_returning(gai("fe80::1%eth0", family=socket.AF_INET6)),
            guards.ADDRESS_NOT_PUBLIC,
        ),
        (resolver_returning(gai("not an address")), guards.ADDRESS_NOT_PUBLIC),
        # one bad address among good ones refuses the lot, wherever it sits in the list
        (resolver_returning(gai("8.8.8.8", "10.0.0.1")), guards.ADDRESS_NOT_PUBLIC),
        (resolver_returning(gai("10.0.0.1", "8.8.8.8")), guards.ADDRESS_NOT_PUBLIC),
        (resolver_returning(gai("8.8.8.8", "1.1.1.1", "127.0.0.1")), guards.ADDRESS_NOT_PUBLIC),
    ],
)
def test_resolve_public_refuses(resolver, message):
    with pytest.raises(Refused) as exc:
        resolve_public("a.example", 443, resolver=resolver)
    assert str(exc.value) == message
    assert CANARY not in str(exc.value) and "a.example" not in str(exc.value)
    assert_no_chained_exception(exc.value)


def test_resolve_public_is_a_plain_synchronous_function_with_no_deadline_of_its_own():
    import inspect

    assert not inspect.iscoroutinefunction(resolve_public)
    assert list(inspect.signature(resolve_public).parameters) == ["host", "port", "resolver"]
    assert not hasattr(guards, "RESOLVE_TIMEOUT")
    assert not hasattr(guards, "asyncio")
    doc = resolve_public.__doc__ or ""
    assert "deadline" in doc and "killed" in doc and "web process" in doc


@pytest.mark.parametrize("host", ["2130706433", "0x7f.1", "127.1", "0x7f000001", "1.2.3", "a.123"])
def test_resolve_public_refuses_odd_numeric_hosts_before_resolving(host):
    with pytest.raises(Refused):
        resolve_public(host, 443, resolver=never_called)


@pytest.mark.parametrize("host", ["2130706433", "0x7f.1", "127.1"])
def test_odd_numeric_hosts_are_refused_even_if_the_resolver_would_say_loopback(host):
    with pytest.raises(Refused):
        resolve_public(host, 443, resolver=resolver_returning(gai("127.0.0.1")))


@pytest.mark.parametrize(
    "host", ["", "a b", "a_b.com", "a.com/x", "[::1]", "fe80::1%eth0", "a" * 64 + ".com", "x" * 254]
)
def test_resolve_public_refuses_malformed_hosts_before_resolving(host):
    with pytest.raises(Refused):
        resolve_public(host, 443, resolver=never_called)


@pytest.mark.parametrize("port", [0, 65536, -1, True, "443", None])
def test_resolve_public_refuses_bad_ports(port):
    with pytest.raises(Refused) as exc:
        resolve_public("a.example", port, resolver=resolver_returning(gai("8.8.8.8")))  # type: ignore[arg-type]
    assert str(exc.value) == guards.URL_PORT


@pytest.mark.parametrize(
    "host", ["127.0.0.1", "10.0.0.1", "::1", "169.254.169.254", "::ffff:8.8.8.8"]
)
def test_ip_literals_are_checked_without_a_lookup(host):
    with pytest.raises(Refused) as exc:
        resolve_public(host, 443, resolver=never_called)
    assert str(exc.value) == guards.ADDRESS_NOT_PUBLIC


def test_public_ip_literal_is_returned_without_a_lookup():
    assert resolve_public("8.8.8.8", 443, resolver=never_called) == ["8.8.8.8"]
    assert resolve_public("2606:4700:4700::1111", 443, resolver=never_called) == [
        "2606:4700:4700::1111"
    ]


def test_resolve_public_returns_all_addresses_in_order_without_duplicates():
    resolver = resolver_returning(
        gai("8.8.8.8", "1.1.1.1", "8.8.8.8") + gai("2606:4700:4700::1111", family=socket.AF_INET6)
    )
    assert resolve_public("a.example", 443, resolver=resolver) == [
        "8.8.8.8",
        "1.1.1.1",
        "2606:4700:4700::1111",
    ]


def test_resolve_public_passes_host_and_port_to_the_resolver():
    seen = []

    def resolver(host, port):
        seen.append((host, port))
        return gai("8.8.8.8")

    resolve_public("a.example", 8443, resolver=resolver)
    assert seen == [("a.example", 8443)]


def test_default_resolver_is_getaddrinfo(monkeypatch):
    calls = []

    def fake_getaddrinfo(host, port, *args, **kwargs):
        calls.append((host, port))
        return gai("8.8.8.8")

    monkeypatch.setattr(guards.socket, "getaddrinfo", fake_getaddrinfo)
    assert resolve_public("a.example", 443) == ["8.8.8.8"]
    assert calls == [("a.example", 443)]


def test_embedding_networks_are_listed_on_purpose_as_a_second_layer():
    # The standard library already refuses most of these ranges. They stay in the tuple so that a
    # change in the library's idea of "global" cannot let an embedded IPv4 address through.
    assert [str(n) for n in guards._EMBEDDING_NETWORKS] == [
        "::/96",
        "::ffff:0.0.0.0/96",
        "64:ff9b::/96",
        "64:ff9b:1::/48",
        "2002::/16",
        "2001::/32",
    ]
