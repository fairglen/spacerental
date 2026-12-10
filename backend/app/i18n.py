"""The language of what the backend itself writes for a customer (U09).

The UI language belongs to the browser: the frontend keeps it in a cookie
and nothing on the server stores it. The API learns it per request from
`Accept-Language`, which the frontend's API client sets to the UI locale
(`frontend/lib/api.ts`). A message that is sent later, outside the customer's
own request — the payment webhook — carries the language in what it was
started with (the Checkout Session's metadata). A message with no customer
request behind it at all — an operator's action — is Portuguese, the
product's home market.
"""

import re

from fastapi import Request

SUPPORTED_LOCALES = ("pt", "en")
DEFAULT_LOCALE = "pt"

# RFC 9110 §12.4.2 qvalue: 0 to 1 with at most three decimals. Anything else
# ("abc", "1.5", "nan") is not a weight and drops its range rather than
# guessing one.
_QVALUE = re.compile(r"^(?:0(?:\.\d{0,3})?|1(?:\.0{0,3})?)$")


def negotiate_language(accept_language: str | None) -> str:
    """Pick a supported language from an `Accept-Language` header.

    Ranges are ranked by q-weight, highest first and header order among
    equals, and the first whose primary subtag is supported wins: so
    `en-GB,en;q=0.9,pt;q=0.8` is English and `pt-PT,pt;q=0.9,en;q=0.5` is
    Portuguese. A range with `q=0`, a malformed q-value or an unsupported
    language is skipped. No header, or nothing usable in it, is Portuguese.
    """
    ranked: list[tuple[float, int, str]] = []
    for position, element in enumerate((accept_language or "").split(",")):
        tag, *params = (part.strip() for part in element.split(";"))
        weight = 1.0
        for param in params:
            name, _, value = (piece.strip() for piece in param.partition("="))
            if name.lower() == "q":
                weight = float(value) if _QVALUE.match(value) else 0.0
                break
        if tag and weight > 0:
            ranked.append((-weight, position, tag.split("-", 1)[0].lower()))
    for _, _, primary in sorted(ranked):
        if primary in SUPPORTED_LOCALES:
            return primary
    return DEFAULT_LOCALE


def normalize_locale(value: str | None) -> str:
    """A locale that came back from somewhere else (Checkout metadata, a
    caller's argument): one we have copy for, or the default — never an
    error, the message still has to go out."""
    return value if value in SUPPORTED_LOCALES else DEFAULT_LOCALE


async def request_locale(request: Request) -> str:
    """FastAPI dependency: the language the customer's UI is in. `async` so
    FastAPI calls it inline instead of through its thread pool."""
    return negotiate_language(request.headers.get("accept-language"))
