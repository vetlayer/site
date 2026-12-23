import asyncio
import time

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from starlette.requests import Request

from vetlayer_site import forms
from vetlayer_site.forms import FormError, read_form
from vetlayer_site.settings import Settings

CANARY = "hunter2"
FORM = "application/x-www-form-urlencoded"
OPTIONS = {"limit", "max_fields", "timeout_s"}


class Receiver:
    def __init__(self, chunks):
        self.chunks = list(chunks)
        self.calls = 0

    async def __call__(self):
        self.calls += 1
        if not self.chunks:
            return {"type": "http.disconnect"}
        body = self.chunks.pop(0)
        return {"type": "http.request", "body": body, "more_body": bool(self.chunks)}


def make_request(chunks=(b"",), content_type=FORM, **headers):
    raw = [(k.replace("_", "-").lower().encode(), str(v).encode()) for k, v in headers.items()]
    if content_type is not None:
        raw.append((b"content-type", content_type.encode()))
    scope = {"type": "http", "method": "POST", "path": "/lint", "query_string": b"", "headers": raw}
    receiver = Receiver(chunks)
    return Request(scope, receiver), receiver


def read(chunks=(b"",), content_type=FORM, **kwargs):
    headers = {k: v for k, v in kwargs.items() if k not in OPTIONS}
    options = {k: v for k, v in kwargs.items() if k in OPTIONS}
    request, receiver = make_request(chunks, content_type, **headers)
    return asyncio.run(read_form(request, **options)), receiver


def refused(chunks=(b"",), content_type=FORM, **kwargs) -> tuple[FormError, Receiver]:
    headers = {k: v for k, v in kwargs.items() if k not in OPTIONS}
    options = {k: v for k, v in kwargs.items() if k in OPTIONS}
    request, receiver = make_request(chunks, content_type, **headers)
    with pytest.raises(FormError) as exc:
        asyncio.run(read_form(request, **options))
    # `from None` hides the cause but keeps __context__, which can hold the raw body
    assert exc.value.__cause__ is None
    assert exc.value.__context__ is None
    return exc.value, receiver


# ---------------------------------------------------------------- refusals first


@pytest.mark.parametrize(
    "content_type",
    [
        None,
        "",
        "application/json",
        "text/plain",
        "multipart/form-data; boundary=x",
        "application/x-www-form-urlencoded-extra",
        "application/x-www-form-urlencoded; charset=latin-1",
        "application/x-www-form-urlencoded; charset=utf-16",
        "text/html, application/x-www-form-urlencoded",
    ],
)
def test_other_content_types_are_415_and_the_body_is_not_read(content_type):
    err, receiver = refused([b"url=" + CANARY.encode()], content_type=content_type)
    assert (err.status, err.detail) == (415, forms.UNSUPPORTED_TYPE)
    assert receiver.calls == 0


def test_declared_length_over_the_limit_is_413_without_reading():
    err, receiver = refused([b"x" * 10], content_length=8193)
    assert (err.status, err.detail) == (413, forms.TOO_LARGE)
    assert receiver.calls == 0


def test_declared_length_over_a_custom_limit_is_413_without_reading():
    err, receiver = refused([b"x"], content_length=11, limit=10)
    assert err.status == 413 and receiver.calls == 0


@pytest.mark.parametrize("length", ["abc", "-1", "+5", "1,2", "1 2", "", "0x10", "1.5", "\u0661"])
def test_a_malformed_content_length_is_400(length):
    err, receiver = refused([b"a=1"], content_length=length)
    assert (err.status, err.detail) == (400, forms.BAD_LENGTH)
    assert receiver.calls == 0


def test_streaming_stops_once_bytes_pass_the_limit_whatever_the_header_says():
    chunks = [b"a" * 1000] * 50
    err, receiver = refused(chunks)  # no Content-Length at all
    assert (err.status, err.detail) == (413, forms.TOO_LARGE)
    assert receiver.calls == 9  # 9 * 1000 > 8192; the other 41 chunks were never pulled


def test_a_lying_content_length_does_not_help():
    chunks = [b"a" * 1000] * 50
    err, receiver = refused(chunks, content_length=10)
    assert err.status == 413
    assert receiver.calls == 9


def test_one_byte_over_the_limit_is_413_and_exactly_the_limit_is_fine():
    err, _ = refused([b"a=" + b"x" * 8], limit=9)
    assert err.status == 413
    form, _ = read([b"a=" + b"x" * 7], limit=9)
    assert form == {"a": "x" * 7}


def test_oversize_in_one_chunk_is_413():
    err, _ = refused([b"a=" + b"x" * 9000])
    assert err.status == 413


@pytest.mark.parametrize(
    ("body", "detail"),
    [
        (b"a=%ff", forms.BAD_ENCODING),
        (b"a=%c3", forms.BAD_ENCODING),
        (b"%ff=1", forms.BAD_ENCODING),
        (b"a=\xff", forms.BAD_ENCODING),
        (b"a=\xc3(", forms.BAD_ENCODING),
        (b"url=a&url=b", forms.DUPLICATE_FIELD),
        (b"url=&url=", forms.DUPLICATE_FIELD),
        (b"url=a&header_value=x&url=b", forms.DUPLICATE_FIELD),
        (b"%75rl=a&url=b", forms.DUPLICATE_FIELD),
        (b"novalue", forms.MALFORMED),
        (b"a=1&&b=2", forms.MALFORMED),
        (b"a=1&", forms.MALFORMED),
        (b"&", forms.MALFORMED),
    ],
)
def test_bad_bodies_are_400(body, detail):
    err, _ = refused([body])
    assert (err.status, err.detail) == (400, detail)


def test_too_many_fields_is_400():
    body = "&".join(f"f{i}=1" for i in range(21)).encode()
    err, _ = refused([body])
    assert (err.status, err.detail) == (400, forms.TOO_MANY_FIELDS)
    body = "&".join(f"f{i}=1" for i in range(21)).encode()
    err, _ = refused([body], max_fields=20)
    assert err.status == 400


@pytest.mark.parametrize("digits", [5000, 100_000])
def test_a_huge_content_length_is_413_without_converting_it(digits):
    err, receiver = refused([b"a=1"], content_length="9" * digits)
    assert (err.status, err.detail) == (413, forms.TOO_LARGE)
    assert receiver.calls == 0


def test_leading_zeros_do_not_count_toward_the_length():
    err, receiver = refused([b"a=1"], content_length="0" * 5000 + "9000")
    assert err.status == 413 and receiver.calls == 0
    assert read([b"a=1"], content_length="0" * 5000 + "3")[0] == {"a": "1"}
    assert read([b"a=1"], content_length="0" * 5000)[0] == {"a": "1"}


class Stalling:
    """Sends the given chunks, then never answers."""

    def __init__(self, chunks):
        self.chunks = list(chunks)

    async def __call__(self):
        if self.chunks:
            return {"type": "http.request", "body": self.chunks.pop(0), "more_body": True}
        await asyncio.sleep(30)


@pytest.mark.parametrize("sent", [[], [b"a=1"], [b"a=1&"] * 3])
def test_a_body_that_stalls_is_408_at_the_deadline(sent):
    request, _ = make_request([b""], content_type=FORM)
    request = Request(request.scope, Stalling(sent))
    started = time.monotonic()
    with pytest.raises(FormError) as exc:
        asyncio.run(read_form(request, timeout_s=0.1))
    assert (exc.value.status, exc.value.detail) == (408, forms.TIMEOUT)
    assert time.monotonic() - started < 2
    assert exc.value.__cause__ is None and exc.value.__context__ is None


def test_the_deadline_covers_the_whole_body_not_each_chunk():
    class Dripping:
        async def __call__(self):
            await asyncio.sleep(0.05)
            return {"type": "http.request", "body": b"a", "more_body": True}

    request, _ = make_request([b""])
    request = Request(request.scope, Dripping())
    with pytest.raises(FormError) as exc:
        asyncio.run(read_form(request, timeout_s=0.2, limit=10_000))
    assert exc.value.status == 408


def test_default_timeout_is_ten_seconds():
    import inspect

    assert inspect.signature(read_form).parameters["timeout_s"].default == 10.0


def test_a_fast_body_is_not_timed_out():
    assert read([b"a=1"], timeout_s=5)[0] == {"a": "1"}


def test_a_client_that_disconnects_mid_body_is_400():
    request, _ = make_request([b"a=1"], content_length=100)

    class Dropper(Receiver):
        async def __call__(self):
            self.calls += 1
            return {"type": "http.disconnect"}

    request = Request(request.scope, Dropper([]))
    with pytest.raises(FormError) as exc:
        asyncio.run(read_form(request))
    assert exc.value.status == 400


@pytest.mark.parametrize(
    "case",
    [
        dict(content_type=None),
        dict(chunks=[b"x" * 9000]),
        dict(chunks=[b"url=" + CANARY.encode() + b"&url=x"]),
        dict(chunks=[b"header_value=" + CANARY.encode() + b"&"]),
        dict(chunks=[CANARY.encode()]),
        dict(chunks=[b"a=\xff" + CANARY.encode()]),
        dict(chunks=[b"a=%ff" + CANARY.encode()]),
        dict(chunks=[b"a=" + CANARY.encode() + b"\xc3"]),
        dict(content_length="9" * 5000 + CANARY),
        dict(chunks=[b"url=" + CANARY.encode() + b"&url=x"], timeout_s=1),
        dict(content_length=CANARY),
        dict(content_type="text/" + CANARY),
    ],
)
def test_errors_carry_a_fixed_status_and_text_never_input(case):
    err, _ = refused(**case)
    assert CANARY not in err.detail and CANARY not in str(err) and CANARY not in repr(err)
    fixed = {
        getattr(forms, n)
        for n in dir(forms)
        if n.isupper() and isinstance(getattr(forms, n), str) and n not in {"FORM_TYPE"}
    }
    assert err.detail in fixed
    assert err.detail.endswith(".")


# ---------------------------------------------------------------- happy path


def test_reads_fields_percent_decoded_with_blanks_kept():
    body = b"url=https%3A%2F%2Fa.com%2Fmcp&header_name=&header_value=p%40ss+word%C3%A9"
    form, _ = read([body])
    assert form == {
        "url": "https://a.com/mcp",
        "header_name": "",
        "header_value": "p@ss wordé",
    }


def test_empty_body_is_an_empty_form():
    assert read([b""])[0] == {}


def test_body_in_several_chunks():
    assert read([b"a=1&b", b"=2&c=", b"3"])[0] == {"a": "1", "b": "2", "c": "3"}


@pytest.mark.parametrize(
    "content_type",
    [FORM, "Application/X-WWW-Form-Urlencoded", f"{FORM}; charset=utf-8", f"{FORM};charset=UTF-8"],
)
def test_content_type_variants_are_accepted(content_type):
    assert read([b"a=1"], content_type=content_type)[0] == {"a": "1"}


def test_a_correct_content_length_is_fine():
    assert read([b"a=1"], content_length=3)[0] == {"a": "1"}


def test_equals_signs_inside_a_value_are_kept():
    assert read([b"a=b=c"])[0] == {"a": "b=c"}


def test_exactly_max_fields_is_fine():
    body = "&".join(f"f{i}=1" for i in range(20)).encode()
    assert len(read([body])[0]) == 20


# ---------------------------------------------------------------- through the app


def make_app() -> TestClient:
    app = FastAPI()

    @app.post("/f")
    async def f(request: Request):
        try:
            form = await read_form(request)
        except FormError as err:
            from fastapi.responses import PlainTextResponse

            return PlainTextResponse(err.detail, status_code=err.status)
        return {"keys": sorted(form)}

    return TestClient(app)


def test_through_a_real_request_chunked_upload_stops_at_the_limit():
    client = make_app()

    def body():
        for _ in range(100):
            yield b"a" * 1000

    r = client.post("/f", content=body(), headers={"content-type": FORM})
    assert r.status_code == 413


def test_through_a_real_request_happy_and_415():
    client = make_app()
    assert client.post("/f", data={"url": "x", "header_value": CANARY}).json() == {
        "keys": ["header_value", "url"]
    }
    r = client.post("/f", json={"url": CANARY})
    assert r.status_code == 415 and CANARY not in r.text


# ---------------------------------------------------------------- settings


def test_trust_fly_client_ip_defaults_off(tmp_path):
    assert Settings(content_dir=tmp_path).trust_fly_client_ip is False


@pytest.mark.parametrize(
    ("value", "expected"),
    [("1", True), ("0", False), ("", False), ("true", False), ("yes", False), (None, False)],
)
def test_trust_fly_client_ip_from_env(monkeypatch, value, expected):
    if value is None:
        monkeypatch.delenv("VETLAYER_SITE_TRUST_FLY_CLIENT_IP", raising=False)
    else:
        monkeypatch.setenv("VETLAYER_SITE_TRUST_FLY_CLIENT_IP", value)
    assert Settings.from_env().trust_fly_client_ip is expected
