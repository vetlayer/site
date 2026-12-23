"""Read a small urlencoded form by hand.

FastAPI's `Form()` validation errors echo the submitted input, and one of our fields is a
credential. So this parses the body itself and its errors are a status plus a fixed sentence.
"""

import asyncio
from urllib.parse import parse_qsl

from starlette.requests import ClientDisconnect, Request

FORM_TYPE = "application/x-www-form-urlencoded"
DEFAULT_LIMIT = 8192
MAX_FIELDS = 20
DEFAULT_TIMEOUT_S = 10.0

UNSUPPORTED_TYPE = "Send the form as application/x-www-form-urlencoded."
TOO_LARGE = "The form is too large."
BAD_LENGTH = "The request has an invalid Content-Length."
BAD_ENCODING = "The form is not valid UTF-8."
DUPLICATE_FIELD = "A form field was sent more than once."
TOO_MANY_FIELDS = "The form has too many fields."
MALFORMED = "The form could not be read."
INCOMPLETE = "The request body was not received."
TIMEOUT = "The form took too long to arrive."


class FormError(Exception):
    """A refused form: an HTTP status and a fixed sentence that never contains input."""

    def __init__(self, status: int, detail: str) -> None:
        super().__init__(detail)
        self.status = status
        self.detail = detail


def _check_content_type(value: str | None) -> None:
    if value is None:
        raise FormError(415, UNSUPPORTED_TYPE)
    media, *params = (part.strip() for part in value.split(";"))
    if media.lower() != FORM_TYPE:
        raise FormError(415, UNSUPPORTED_TYPE)
    for param in params:
        name, _, setting = param.partition("=")
        if name.strip().lower() == "charset" and setting.strip().strip('"').lower() != "utf-8":
            raise FormError(415, UNSUPPORTED_TYPE)


async def read_form(
    request: Request,
    *,
    limit: int = DEFAULT_LIMIT,
    max_fields: int = MAX_FIELDS,
    timeout_s: float = DEFAULT_TIMEOUT_S,
) -> dict[str, str]:
    """Read the urlencoded body into a dict, or raise FormError.

    Every FormError is raised outside any `except` block, so it has no __context__: the exceptions
    from decoding and parsing hold the raw body, which may hold a credential.
    """
    _check_content_type(request.headers.get("content-type"))

    declared = request.headers.get("content-length")
    if declared is not None:
        if not (declared.isascii() and declared.isdigit()):
            raise FormError(400, BAD_LENGTH)
        digits = declared.lstrip("0")
        # More digits than the limit has means a bigger number; never convert a huge digit string.
        if len(digits) > len(str(limit)) or int(digits or "0") > limit:
            raise FormError(413, TOO_LARGE)

    failure: tuple[int, str] | None = None
    received = bytearray()
    try:
        async with asyncio.timeout(timeout_s):  # one deadline for the whole body
            async for chunk in request.stream():
                received += chunk
                if len(received) > limit:  # whatever the header said, stop reading here
                    failure = (413, TOO_LARGE)
                    break
    except ClientDisconnect:
        failure = (400, INCOMPLETE)
    except TimeoutError:
        failure = (408, TIMEOUT)
    if failure:
        raise FormError(*failure)

    text: str | None
    try:
        text = bytes(received).decode("utf-8")
    except UnicodeDecodeError:
        text = None
    if text is None:
        raise FormError(400, BAD_ENCODING)
    if not text:
        return {}

    pairs: list[tuple[str, str]] | None = None
    try:
        pairs = parse_qsl(
            text,
            keep_blank_values=True,
            strict_parsing=True,
            encoding="utf-8",
            errors="strict",
            max_num_fields=max_fields,
        )
    except UnicodeDecodeError:
        failure = (400, BAD_ENCODING)
    except ValueError as err:
        too_many = "Max number of fields" in str(err)
        failure = (400, TOO_MANY_FIELDS if too_many else MALFORMED)
    if pairs is None:
        raise FormError(*(failure or (400, MALFORMED)))

    form: dict[str, str] = {}
    for name, value in pairs:
        if name in form:
            raise FormError(400, DUPLICATE_FIELD)
        form[name] = value
    return form
