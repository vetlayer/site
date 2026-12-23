"""Read a small urlencoded form by hand.

FastAPI's `Form()` validation errors echo the submitted input, and one of our fields is a
credential. So this parses the body itself and its errors are a status plus a fixed sentence.
"""

from urllib.parse import parse_qsl

from starlette.requests import ClientDisconnect, Request

FORM_TYPE = "application/x-www-form-urlencoded"
DEFAULT_LIMIT = 8192
MAX_FIELDS = 20

UNSUPPORTED_TYPE = "Send the form as application/x-www-form-urlencoded."
TOO_LARGE = "The form is too large."
BAD_LENGTH = "The request has an invalid Content-Length."
BAD_ENCODING = "The form is not valid UTF-8."
DUPLICATE_FIELD = "A form field was sent more than once."
TOO_MANY_FIELDS = "The form has too many fields."
MALFORMED = "The form could not be read."
INCOMPLETE = "The request body was not received."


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
    request: Request, *, limit: int = DEFAULT_LIMIT, max_fields: int = MAX_FIELDS
) -> dict[str, str]:
    _check_content_type(request.headers.get("content-type"))

    declared = request.headers.get("content-length")
    if declared is not None:
        if not (declared.isascii() and declared.isdigit()):
            raise FormError(400, BAD_LENGTH)
        if int(declared) > limit:
            raise FormError(413, TOO_LARGE)

    received = bytearray()
    try:
        async for chunk in request.stream():
            received += chunk
            if len(received) > limit:  # whatever the header said, stop reading here
                raise FormError(413, TOO_LARGE)
    except ClientDisconnect:
        raise FormError(400, INCOMPLETE) from None

    try:
        text = bytes(received).decode("utf-8")
    except UnicodeDecodeError:
        raise FormError(400, BAD_ENCODING) from None
    if not text:
        return {}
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
        raise FormError(400, BAD_ENCODING) from None
    except ValueError as err:
        too_many = "max_num_fields" in str(err) or "Max number of fields" in str(err)
        raise FormError(400, TOO_MANY_FIELDS if too_many else MALFORMED) from None

    form: dict[str, str] = {}
    for name, value in pairs:
        if name in form:
            raise FormError(400, DUPLICATE_FIELD)
        form[name] = value
    return form
