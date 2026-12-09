"""Email notifications boundary.

Mirrors `app/payments.py`'s shape: an `EmailGateway` interface with three
implementations chosen by `EMAIL_MODE`, so routers never know which one is
live. **Nothing outside this module may know about Resend or SES.**

* `stub` (default) — `StubEmailGateway`: no account, no network, no
  credentials. Every "sent" message is appended to an in-memory list and
  logged at INFO, so `docker-compose up` with zero credentials still lets a
  developer (or a test) see exactly what would have gone out.
* `ses` (production, E20) — `SesEmailGateway`: Amazon SES through boto3,
  with the credentials of the environment (the instance role) — no key in
  the `.env`. The sending domain is verified by Terraform (infra/prod/
  email.tf) and the owner's DNS records; the account must be out of the
  SES sandbox (runbook, Phase 4). Missing `AWS_REGION` raises at import.
* `live` — `ResendEmailGateway`: a plain HTTPS POST to Resend's API via
  `httpx` (already a dependency — no vendor SDK needed for a single
  endpoint). Missing `RESEND_API_KEY` raises at import time rather than
  degrading to the stub; a stub silently running in production would be far
  worse than a crash. Kept as the second provider.

There is deliberately no real message broker here (no Redis/Celery anywhere
else in this stack — CLAUDE.md §11). `enqueue_email` schedules delivery on
FastAPI's built-in `BackgroundTasks`, which is an honest implementation of
"the HTTP response returns without waiting on delivery" at this project's
current scale. Call sites depend only on `enqueue_email`, so swapping in a
real queue later means changing the body of that one function, not every
router that sends an email.
"""

import asyncio
import logging
import re
import uuid
from abc import ABC, abstractmethod
from collections import deque
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal
from functools import cache
from html import escape
from typing import Any
from urllib.parse import quote
from zoneinfo import ZoneInfo

import boto3
import httpx
from botocore.exceptions import BotoCoreError, ClientError
from fastapi import BackgroundTasks

from app.config import BRAND_NAME, settings
from app.i18n import DEFAULT_LOCALE, normalize_locale

logger = logging.getLogger("app.email")

STUB_MODE = "stub"
LIVE_MODE = "live"
SES_MODE = "ses"

LISBON_TZ = ZoneInfo("Europe/Lisbon")

RESEND_API_URL = "https://api.resend.com/emails"


class EmailNotConfiguredError(RuntimeError):
    """Live mode is selected but the email configuration is incomplete."""


class EmailProviderError(RuntimeError):
    """The email provider rejected or could not serve the request."""


@dataclass(frozen=True)
class EmailMessage:
    to: str
    subject: str
    html_body: str
    text_body: str
    # Who a reply should go to, when that is not the sender (C17: a help
    # request is sent to support but answered to the customer).
    reply_to: str | None = None


class EmailGateway(ABC):
    """The interface routers depend on. Neither implementation leaks a
    provider type past this module."""

    @abstractmethod
    async def send(self, message: EmailMessage) -> None:
        """Send `message`. Raise EmailProviderError on failure."""


class ResendEmailGateway(EmailGateway):
    """Real Resend. Selected by EMAIL_MODE=live.

    Chosen over Postmark for this project: Resend's send call is a single
    POST with a JSON body and an API-key bearer header, with no prior
    domain/signature setup required to send a first test message, which
    keeps "live mode" reachable without extra account provisioning beyond
    the API key itself.
    """

    def __init__(self, api_key: str, from_address: str) -> None:
        self._api_key = api_key
        self._from = from_address

    async def send(self, message: EmailMessage) -> None:
        async with httpx.AsyncClient(timeout=10.0) as client:
            try:
                response = await client.post(
                    RESEND_API_URL,
                    headers={"Authorization": f"Bearer {self._api_key}"},
                    json={
                        "from": self._from,
                        "to": [message.to],
                        "subject": message.subject,
                        "html": message.html_body,
                        "text": message.text_body,
                        **({"reply_to": message.reply_to} if message.reply_to else {}),
                    },
                )
                response.raise_for_status()
            except httpx.HTTPError as exc:
                raise EmailProviderError(str(exc)) from exc


class SesEmailGateway(EmailGateway):
    """Amazon SES (the v2 API). Selected by EMAIL_MODE=ses (E20).

    Credentials come from the environment — the instance role in
    production, whose policy allows `ses:SendEmail` on the verified domain
    identity only — so nothing secret lives in the `.env`. boto3 is
    synchronous; the call runs in a worker thread. One client per gateway,
    built once (thread-safe).
    """

    def __init__(self, from_address: str, region: str, client: Any = None) -> None:
        self._from = from_address
        self._client = client if client is not None else boto3.client("sesv2", region_name=region)

    async def send(self, message: EmailMessage) -> None:
        params: dict[str, Any] = {
            "FromEmailAddress": self._from,
            "Destination": {"ToAddresses": [message.to]},
            "Content": {
                "Simple": {
                    "Subject": {"Data": message.subject, "Charset": "UTF-8"},
                    "Body": {
                        "Text": {"Data": message.text_body, "Charset": "UTF-8"},
                        "Html": {"Data": message.html_body, "Charset": "UTF-8"},
                    },
                }
            },
        }
        if message.reply_to:
            params["ReplyToAddresses"] = [message.reply_to]
        try:
            await asyncio.to_thread(self._client.send_email, **params)
        except ClientError as exc:
            error = exc.response.get("Error", {})
            raise EmailProviderError(
                f"{error.get('Code', 'ClientError')}: {error.get('Message', str(exc))}"
            ) from exc
        except BotoCoreError as exc:
            raise EmailProviderError(str(exc)) from exc


class StubEmailGateway(EmailGateway):
    """Credential-free local stand-in. Selected by EMAIL_MODE=stub (default).

    `sent` is the observable side effect tests and local debugging assert
    against instead of a Resend dashboard.
    """

    def __init__(self) -> None:
        self.sent: list[EmailMessage] = []

    async def send(self, message: EmailMessage) -> None:
        self.sent.append(message)
        logger.info(
            "STUB EMAIL to=%s subject=%r\n%s",
            message.to,
            message.subject,
            message.text_body,
        )


# ─── Content templates ─────────────────────────────────────────────────────
#
# Portuguese is the language of every template; the booking confirmation and
# cancellation also exist in English (U09) and take a `locale` — see
# `app/i18n.py` for where it comes from on each send path.

_WEEKDAYS = {
    "pt": (
        "segunda-feira",
        "terça-feira",
        "quarta-feira",
        "quinta-feira",
        "sexta-feira",
        "sábado",
        "domingo",
    ),
    "en": ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"),
}
_MONTHS = {
    "pt": (
        "janeiro",
        "fevereiro",
        "março",
        "abril",
        "maio",
        "junho",
        "julho",
        "agosto",
        "setembro",
        "outubro",
        "novembro",
        "dezembro",
    ),
    "en": (
        "January",
        "February",
        "March",
        "April",
        "May",
        "June",
        "July",
        "August",
        "September",
        "October",
        "November",
        "December",
    ),
}


def _format_date(when: datetime, locale: str) -> str:
    """The day as "8 de outubro de 2026" / "8 October 2026", Lisbon local time."""
    local = when.astimezone(LISBON_TZ)
    month = _MONTHS[locale][local.month - 1]
    if locale == "en":
        return f"{local.day} {month} {local.year}"
    return f"{local.day} de {month} de {local.year}"


def _format_datetime(start: datetime, end: datetime, locale: str) -> tuple[str, str]:
    """Return (date, time-range) strings in `locale`, Lisbon local time.

    Hand-rolled instead of relying on the system locale: slim Docker Python
    images don't ship `pt_PT`, and adding one is more moving parts than a
    12-entry lookup table.
    """
    local_start = start.astimezone(LISBON_TZ)
    local_end = end.astimezone(LISBON_TZ)
    date_str = f"{_WEEKDAYS[locale][local_start.weekday()]}, {_format_date(start, locale)}"
    joiner = "to" if locale == "en" else "às"
    time_str = f"{local_start.strftime('%H:%M')} {joiner} {local_end.strftime('%H:%M')}"
    return date_str, time_str


def _format_datetime_pt(start: datetime, end: datetime) -> tuple[str, str]:
    return _format_datetime(start, end, "pt")


def format_datetime_pt(start: datetime, end: datetime) -> tuple[str, str]:
    """`_format_datetime_pt` for callers outside this module (K03)."""
    return _format_datetime_pt(start, end)


def _format_date_pt(when: datetime) -> str:
    return _format_date(when, "pt")


# ─── The shell every HTML email is sent in (U09) ───────────────────────────
#
# Mail clients are not browsers: Outlook renders with Word, Gmail drops most
# of a stylesheet. So the layout is tables with inline styles, at most 600 px
# wide, with the font repeated on every cell that holds text (Outlook does
# not inherit it into a nested table). The one <style> block is progressive
# enhancement only — the narrow-screen padding and the dark palette for the
# clients that honour `prefers-color-scheme` (Apple Mail, iOS Mail); a client
# that ignores it shows the light version or applies its own inversion, which
# the mid-tone brand green of the logo and the links survives.

_FONT = "-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,Helvetica,Arial,sans-serif"
_TEXT_COLOR = "#1f2a24"
_MUTED_COLOR = "#5b6b62"
# The site's primary: 5.1:1 on white, so it can carry link and button text.
_BRAND_COLOR = "#3d7a5e"
_RULE_COLOR = "#dfe7e2"

_SHELL_CSS = (
    ":root{color-scheme:light dark;supported-color-schemes:light dark}"
    f".fs-card a{{color:{_BRAND_COLOR}}}"
    # A body that opens with a bare <p> (the messages not restyled yet) would
    # add its top margin to the card's padding.
    ".fs-pad>:first-child{margin-top:0}"
    "@media only screen and (max-width:620px){.fs-pad{padding:24px 20px!important}}"
    "@media (prefers-color-scheme:dark){"
    ".fs-bg{background-color:#111714!important}"
    ".fs-card{background-color:#1a221e!important;border-color:#2b3832!important}"
    ".fs-text,.fs-heading{color:#e7efea!important}"
    ".fs-muted{color:#a9b8b0!important}"
    ".fs-summary{background-color:#222d28!important;border-color:#2f4037!important}"
    ".fs-rule{border-color:#2b3832!important}"
    ".fs-card a{color:#8fd0ad!important}"
    ".fs-button{border-color:#8fd0ad!important}"
    "}"
)

# The logo file is 600 x 546; shown 120 px wide in the signature.
_LOGO_WIDTH = 120
_LOGO_HEIGHT = 109

_SIGN_OFF = {
    "pt": ("Até breve,", f"A equipa {BRAND_NAME}"),
    "en": ("See you soon,", f"The {BRAND_NAME} team"),
}


def _sign_off_text(locale: str) -> str:
    greeting, team = _SIGN_OFF[locale]
    return f"{greeting}\n{team}\n"


def _sign_off_html(locale: str) -> str:
    greeting, team = _SIGN_OFF[locale]
    return f'<p style="margin:28px 0 12px">{escape(greeting)}<br />{escape(team)}</p>'


# Every customer email ends the same way; the operator-facing support mail
# (an internal forward) does not. The logo follows in the shell, so in a
# customer email it sits right below "A equipa FlowSpace".
SIGN_OFF_TEXT = _sign_off_text("pt")
SIGN_OFF_HTML = _sign_off_html("pt")


def _branded(html_body: str, *, lang: str = DEFAULT_LOCALE, preheader: str = "") -> str:
    """The shell of every HTML email: `html_body` in a 600 px card, closed by
    the logo — small, in the signature, no longer the first thing shown (U09;
    it opened every email since B50). The logo is an absolute URL on the
    frontend, where the brand set is served, with its size in attributes so a
    client that ignores CSS still sizes it. `preheader` is the line an inbox
    shows next to the subject. The text part carries neither."""
    logo = f"{settings.FRONTEND_URL.rstrip('/')}/brand/logo-email.png"
    hidden = (
        '<div style="display:none;max-height:0;overflow:hidden;opacity:0;mso-hide:all">'
        f"{escape(preheader)}</div>"
        if preheader
        else ""
    )
    return (
        "<!DOCTYPE html>"
        f'<html lang="{escape(lang, quote=True)}">'
        "<head>"
        '<meta charset="utf-8" />'
        '<meta name="viewport" content="width=device-width, initial-scale=1" />'
        '<meta name="color-scheme" content="light dark" />'
        '<meta name="supported-color-schemes" content="light dark" />'
        f"<title>{escape(BRAND_NAME)}</title>"
        f"<style>{_SHELL_CSS}</style>"
        "</head>"
        '<body class="fs-bg" style="margin:0;padding:0;background-color:#f4f7f5">'
        f"{hidden}"
        '<table role="presentation" class="fs-bg" width="100%" cellpadding="0" cellspacing="0" '
        'border="0" style="background-color:#f4f7f5">'
        '<tr><td align="center" style="padding:24px 12px">'
        '<!--[if mso]><table role="presentation" width="600" align="center" cellpadding="0" '
        'cellspacing="0" border="0"><tr><td><![endif]-->'
        '<table role="presentation" class="fs-card" width="100%" cellpadding="0" cellspacing="0" '
        'border="0" style="max-width:600px;background-color:#ffffff;'
        f'border:1px solid {_RULE_COLOR};border-radius:12px">'
        '<tr><td class="fs-pad fs-text" align="left" style="padding:32px;'
        f'font-family:{_FONT};font-size:16px;line-height:1.5;color:{_TEXT_COLOR}">'
        f"{html_body}"
        f'<img src="{escape(logo, quote=True)}" width="{_LOGO_WIDTH}" height="{_LOGO_HEIGHT}" '
        f'alt="{escape(BRAND_NAME, quote=True)}" '
        f'style="display:block;width:{_LOGO_WIDTH}px;height:auto;border:0" />'
        "</td></tr></table>"
        "<!--[if mso]></td></tr></table><![endif]-->"
        "</td></tr></table>"
        "</body></html>"
    )


def _heading_html(text: str) -> str:
    return (
        f'<h1 class="fs-heading" style="margin:0 0 8px;font-family:{_FONT};font-size:24px;'
        f'line-height:1.3;font-weight:700;color:{_TEXT_COLOR}">{escape(text)}</h1>'
    )


def _summary_html(rows: list[tuple[str, str]]) -> str:
    """Label/value pairs in one tinted block — the booking at a glance."""
    cells = "".join(
        "<tr>"
        f'<td class="fs-muted" width="84" valign="top" style="padding:6px 12px 6px 0;'
        f"font-family:{_FONT};font-size:14px;line-height:1.5;color:{_MUTED_COLOR};"
        f'white-space:nowrap">{escape(label)}</td>'
        f'<td class="fs-text" valign="top" style="padding:6px 0;font-family:{_FONT};'
        f'font-size:16px;line-height:1.4;font-weight:600;color:{_TEXT_COLOR}">{escape(value)}</td>'
        "</tr>"
        for label, value in rows
    )
    # The space below is padding on a cell: Outlook ignores a table's margin.
    return (
        '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0">'
        '<tr><td style="padding:0 0 24px">'
        '<table role="presentation" class="fs-summary" width="100%" cellpadding="0" '
        'cellspacing="0" border="0" style="background-color:#eef5f1;border:1px solid #dbe8e1;'
        'border-radius:10px">'
        '<tr><td style="padding:12px 20px">'
        '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0">'
        f"{cells}"
        "</table></td></tr></table>"
        "</td></tr></table>"
    )


def _secondary_action_html(*, note: str, label: str, url: str) -> str:
    """An outlined button under a rule, with the one line that explains it:
    there when wanted, out of the way of the message itself."""
    safe_url = escape(url, quote=True)
    return (
        '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0">'
        f'<tr><td class="fs-rule fs-muted" style="border-top:1px solid {_RULE_COLOR};'
        f"padding:20px 0 12px;font-family:{_FONT};font-size:14px;line-height:1.5;"
        f'color:{_MUTED_COLOR}">{escape(note)}</td></tr>'
        "<tr><td>"
        '<table role="presentation" cellpadding="0" cellspacing="0" border="0"><tr>'
        f'<td class="fs-button" style="border:1px solid {_BRAND_COLOR};border-radius:8px;'
        f'padding:9px 18px;font-family:{_FONT};font-size:15px;line-height:1.4;font-weight:600">'
        f'<a href="{safe_url}" style="color:{_BRAND_COLOR};text-decoration:none">'
        f"{escape(label)}</a></td>"
        "</tr></table>"
        "</td></tr></table>"
    )


# ─── Where the booked space is ─────────────────────────────────────────────


@dataclass(frozen=True)
class EmailLocation:
    """The address of a booking's space as the confirmation shows it."""

    lines: tuple[str, ...]
    directions_url: str | None


def space_location(space: Any) -> EmailLocation | None:
    """The address and the "Como chegar" link of a space, from its own
    columns — the same rules as the app's "Onde estamos" block
    (`frontend/lib/location.ts`): street, then "postcode city", built only
    from the parts that exist; directions to the coordinates when the space
    has them, otherwise a search for the address. None when the space says
    nothing about where it is."""

    def clean(value: str | None) -> str:
        return (value or "").strip()

    locality = " ".join(part for part in (clean(space.postal_code), clean(space.city)) if part)
    lines = tuple(line for line in (clean(space.address), locality) if line)
    if space.latitude is not None and space.longitude is not None:
        directions_url: str | None = (
            f"https://www.google.com/maps/dir/?api=1&destination={space.latitude},{space.longitude}"
        )
    elif lines:
        directions_url = (
            f"https://www.google.com/maps/search/?api=1&query={quote(', '.join(lines), safe='')}"
        )
    else:
        directions_url = None
    if not lines and directions_url is None:
        return None
    return EmailLocation(lines=lines, directions_url=directions_url)


# ─── Booking confirmation and cancellation ─────────────────────────────────

_BOOKING_COPY: dict[str, dict[str, str]] = {
    "pt": {
        "confirmed_subject": "Reserva confirmada — {room}",
        "confirmed_heading": "Reserva confirmada",
        "confirmed_lead": "Está tudo pronto. Estes são os dados da sua reserva:",
        "changed_subject": "Reserva alterada — {room}",
        "changed_heading": "Reserva alterada",
        "changed_lead": "A sua reserva foi alterada. Estes são os novos dados:",
        "cancelled_subject": "Reserva cancelada — {room}",
        "cancelled_heading": "Reserva cancelada",
        "cancelled_lead": "A sua reserva foi cancelada.",
        "space": "Espaço",
        "room": "Sala",
        "date": "Data",
        "time": "Horário",
        "address": "Morada",
        "directions": "Como chegar",
        "cancel_note": "Mudança de planos? Pode cancelar até 24 horas antes do início.",
        "cancel_action": "Cancelar reserva",
        "cancel_text": "Pode cancelar esta reserva (até 24 horas antes do início) em:",
        "credit": "As {hours} pagas ficaram no seu banco de horas, válidas até {until}.",
        "credit_link": "Pode usá-las numa nova reserva",
        "credit_tail": ", sem novo pagamento.",
        "credit_text": "Pode usá-las numa nova reserva, sem novo pagamento:",
        "rebook_note": "Pode fazer uma nova reserva quando quiser.",
        "rebook_action": "Fazer nova reserva",
        "rebook_text": "Pode fazer uma nova reserva em:",
    },
    "en": {
        "confirmed_subject": "Booking confirmed — {room}",
        "confirmed_heading": "Booking confirmed",
        "confirmed_lead": "You're all set. Here are your booking details:",
        "changed_subject": "Booking changed — {room}",
        "changed_heading": "Booking changed",
        "changed_lead": "Your booking has been changed. These are the new details:",
        "cancelled_subject": "Booking cancelled — {room}",
        "cancelled_heading": "Booking cancelled",
        "cancelled_lead": "Your booking has been cancelled.",
        "space": "Space",
        "room": "Room",
        "date": "Date",
        "time": "Time",
        "address": "Address",
        "directions": "Get directions",
        "cancel_note": "Change of plans? You can cancel up to 24 hours before the start.",
        "cancel_action": "Cancel booking",
        "cancel_text": "You can cancel this booking (up to 24 hours before the start) at:",
        "credit": "The {hours} you paid for are now in your hour bank, valid until {until}.",
        "credit_link": "You can use them for a new booking",
        "credit_tail": ", with no new payment.",
        "credit_text": "You can use them for a new booking, with no new payment:",
        "rebook_note": "You can make a new booking whenever you like.",
        "rebook_action": "Make a new booking",
        "rebook_text": "You can make a new booking at:",
    },
}


def _format_hours(hours: Decimal, locale: str) -> str:
    text = f"{hours:.2f}".rstrip("0").rstrip(".")
    if locale == "en":
        return f"{text} hour" if text == "1" else f"{text} hours"
    text = text.replace(".", ",")
    return f"{text} hora" if text == "1" else f"{text} horas"


def _booking_rows(
    copy: dict[str, str], *, space_name: str, room_name: str, date_str: str, time_str: str
) -> list[tuple[str, str]]:
    return [
        (copy["space"], space_name),
        (copy["room"], room_name),
        (copy["date"], date_str),
        (copy["time"], time_str),
    ]


def booking_confirmation_email(
    *,
    to: str,
    space_name: str,
    room_name: str,
    start_time: datetime,
    end_time: datetime,
    changed: bool = False,
    location: EmailLocation | None = None,
    locale: str = DEFAULT_LOCALE,
) -> EmailMessage:
    """The confirmation; with `changed`, the same message for a booking an
    operator moved (A01) — its heading and one line differ, not the template.

    Heading, one line, the booking in a summary block, where the space is
    (`location`, when the space has an address) and how to get there, then
    "Cancelar reserva" as the secondary action it is (U09)."""
    locale = normalize_locale(locale)
    copy = _BOOKING_COPY[locale]
    kind = "changed" if changed else "confirmed"
    date_str, time_str = _format_datetime(start_time, end_time, locale)
    cancel_url = f"{settings.FRONTEND_URL}/dashboard"
    rows = _booking_rows(
        copy, space_name=space_name, room_name=room_name, date_str=date_str, time_str=time_str
    )

    location_text = location_html = ""
    if location is not None:
        if location.lines:
            location_text += f"{copy['address']}: {', '.join(location.lines)}\n"
            location_html += (
                f'<p class="fs-muted" style="margin:0 0 2px;font-size:14px;color:{_MUTED_COLOR}">'
                f"{escape(copy['address'])}</p>"
                '<p style="margin:0 0 6px">'
                f"{'<br />'.join(escape(line) for line in location.lines)}</p>"
            )
        if location.directions_url:
            location_text += f"{copy['directions']}: {location.directions_url}\n"
            location_html += (
                '<p style="margin:0">'
                f'<a href="{escape(location.directions_url, quote=True)}" '
                f'style="color:{_BRAND_COLOR};font-weight:600">{escape(copy["directions"])}</a></p>'
            )
        location_text += "\n"
        location_html = (
            '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0">'
            f'<tr><td class="fs-text" style="padding:0 0 28px;font-family:{_FONT};font-size:16px;'
            f'line-height:1.5;color:{_TEXT_COLOR}">{location_html}</td></tr></table>'
        )

    text_body = (
        f"{copy[f'{kind}_heading']}\n\n"
        f"{copy[f'{kind}_lead']}\n\n"
        + "".join(f"{label}: {value}\n" for label, value in rows)
        + "\n"
        f"{location_text}"
        f"{copy['cancel_text']}\n"
        f"{cancel_url}\n\n"
        f"{_sign_off_text(locale)}"
    )
    html_body = (
        _heading_html(copy[f"{kind}_heading"])
        + f'<p style="margin:0 0 20px">{escape(copy[f"{kind}_lead"])}</p>'
        + _summary_html(rows)
        + location_html
        + _secondary_action_html(
            note=copy["cancel_note"], label=copy["cancel_action"], url=cancel_url
        )
        + _sign_off_html(locale)
    )
    return EmailMessage(
        to=to,
        subject=copy[f"{kind}_subject"].format(room=room_name),
        html_body=_branded(
            html_body, lang=locale, preheader=f"{room_name}, {date_str}, {time_str}"
        ),
        text_body=text_body,
    )


def booking_cancellation_email(
    *,
    to: str,
    space_name: str,
    room_name: str,
    start_time: datetime,
    end_time: datetime,
    credit_hours: Decimal | None = None,
    credit_expires_at: datetime | None = None,
    locale: str = DEFAULT_LOCALE,
) -> EmailMessage:
    locale = normalize_locale(locale)
    copy = _BOOKING_COPY[locale]
    date_str, time_str = _format_datetime(start_time, end_time, locale)
    browse_url = f"{settings.FRONTEND_URL}/spaces"
    bank_url = f"{settings.FRONTEND_URL}/dashboard"
    rows = _booking_rows(
        copy, space_name=space_name, room_name=room_name, date_str=date_str, time_str=time_str
    )
    # K01: the paid hours are in the bank, not refunded — say so, with the
    # expiry, so the customer knows what to do with them.
    credit_text = credit_html = ""
    if credit_hours is not None and credit_hours > 0 and credit_expires_at is not None:
        credit = copy["credit"].format(
            hours=_format_hours(credit_hours, locale), until=_format_date(credit_expires_at, locale)
        )
        credit_text = f"{credit} {copy['credit_text']}\n{bank_url}\n\n"
        credit_html = (
            f'<p style="margin:0 0 24px">{escape(credit)} '
            f'<a href="{escape(bank_url, quote=True)}" style="color:{_BRAND_COLOR}">'
            f"{escape(copy['credit_link'])}</a>{escape(copy['credit_tail'])}</p>"
        )
    text_body = (
        f"{copy['cancelled_heading']}\n\n"
        f"{copy['cancelled_lead']}\n\n"
        + "".join(f"{label}: {value}\n" for label, value in rows)
        + "\n"
        f"{credit_text}"
        f"{copy['rebook_text']}\n{browse_url}\n\n"
        f"{_sign_off_text(locale)}"
    )
    html_body = (
        _heading_html(copy["cancelled_heading"])
        + f'<p style="margin:0 0 20px">{escape(copy["cancelled_lead"])}</p>'
        + _summary_html(rows)
        + credit_html
        + _secondary_action_html(
            note=copy["rebook_note"], label=copy["rebook_action"], url=browse_url
        )
        + _sign_off_html(locale)
    )
    return EmailMessage(
        to=to,
        subject=copy["cancelled_subject"].format(room=room_name),
        html_body=_branded(html_body, lang=locale),
        text_body=text_body,
    )


SUPPORT_CATEGORY_LABELS_PT = {
    "technical": "Problema técnico",
    "booking": "Reserva",
    "payment": "Pagamento",
    "package": "Pack",
    "other": "Outro",
}


def support_request_email(
    *,
    request_id: uuid.UUID,
    category: str,
    message: str,
    contact_email: str,
    context: dict,
    user_id: uuid.UUID | None,
    booking_id: uuid.UUID | None,
) -> EmailMessage:
    """A help-form request, sent to the support mailbox (C17).

    Reply-To is the customer, so whoever reads it just hits reply. Every value
    below came from a public form: the HTML part escapes all of it.
    """
    reference = request_id.hex[:8].upper()
    label = SUPPORT_CATEGORY_LABELS_PT.get(str(category), str(category))
    facts = [
        ("Referência", f"#{reference}"),
        ("Assunto", label),
        ("Email", contact_email),
        ("Utilizador", str(user_id) if user_id else "sem sessão iniciada"),
        ("Reserva", str(booking_id) if booking_id else "—"),
        ("Página", context.get("page_url", "—")),
        ("Ecrã", context.get("viewport", "—")),
        ("Browser", context.get("user_agent", "—")),
        ("Versão", context.get("app_version", "—")),
        ("Enviado às", context.get("timestamp", "—")),
    ]
    # K03: straight to the request in the admin inbox.
    admin_url = f"{settings.FRONTEND_URL}/admin/support/{request_id}"
    text_body = (
        f"Novo pedido de ajuda #{reference}\n\n{message}\n\n"
        + "\n".join(f"{name}: {value}" for name, value in facts)
        + f"\n\nAbrir no painel: {admin_url}\n"
        + "Responda a este email para falar com o cliente.\n"
    )
    html_body = (
        f"<p>Novo pedido de ajuda <strong>#{escape(reference)}</strong></p>"
        f'<p style="white-space:pre-wrap">{escape(message)}</p>'
        "<ul>"
        + "".join(f"<li><strong>{escape(n)}:</strong> {escape(str(v))}</li>" for n, v in facts)
        + f'</ul><p><a href="{escape(admin_url)}">Abrir no painel</a></p>'
        "<p>Responda a este email para falar com o cliente.</p>"
    )
    return EmailMessage(
        to=settings.SUPPORT_INBOX_EMAIL,
        subject=f"[Ajuda] {label} — #{reference}",
        html_body=_branded(html_body),
        text_body=text_body,
        reply_to=contact_email,
    )


def support_request_received_email(
    *,
    to: str,
    reference: str,
    category: str,
    message: str,
    booking_summary: str | None,
) -> EmailMessage:
    """The requester's copy of their own help request (K03): what they sent,
    quoted verbatim but escaped, and where the answer will come from. Reply-To
    is the support inbox so a reply lands next to the original."""
    label = SUPPORT_CATEGORY_LABELS_PT.get(str(category), str(category))
    subject = f"[{BRAND_NAME}] Recebemos o seu pedido #{reference}"
    booking_text = f"Reserva: {booking_summary}\n" if booking_summary else ""
    booking_html = (
        f"<li><strong>Reserva:</strong> {escape(booking_summary)}</li>" if booking_summary else ""
    )
    text_body = (
        f"Obrigado por nos contactar. Recebemos o seu pedido #{reference} e vamos "
        "responder o mais depressa possível.\n\n"
        f"Assunto: {label}\n"
        f"{booking_text}"
        f"\nA sua mensagem:\n{message}\n\n"
        f"Respondemos por email para {to}. Se quiser acrescentar algo, "
        "responda a este email.\n\n"
        f"{SIGN_OFF_TEXT}"
    )
    html_body = (
        f"<p>Obrigado por nos contactar. Recebemos o seu pedido <strong>#{escape(reference)}"
        "</strong> e vamos responder o mais depressa possível.</p>"
        "<ul>"
        f"<li><strong>Assunto:</strong> {escape(label)}</li>"
        f"{booking_html}"
        "</ul>"
        "<p>A sua mensagem:</p>"
        f'<blockquote style="white-space:pre-wrap">{escape(message)}</blockquote>'
        f"<p>Respondemos por email para {escape(to)}. Se quiser acrescentar algo, "
        "responda a este email.</p>"
        f"{SIGN_OFF_HTML}"
    )
    return EmailMessage(
        to=to,
        subject=subject,
        html_body=_branded(html_body),
        text_body=text_body,
        reply_to=settings.SUPPORT_INBOX_EMAIL,
    )


def password_reset_email(*, to: str, link: str) -> EmailMessage:
    """The self-service reset link (G03), also what an operator sends from the
    customer's page. Valid for one hour, single use."""
    subject = f"Repor a password — {BRAND_NAME}"
    text_body = (
        "Recebemos um pedido para repor a password da sua conta.\n\n"
        "Para escolher uma nova password, abra esta ligação (válida durante 60 minutos):\n"
        f"{link}\n\n"
        "Se não fez este pedido, ignore este email: a sua password mantém-se.\n\n"
        f"{SIGN_OFF_TEXT}"
    )
    safe_link = escape(link, quote=True)
    html_body = (
        "<p>Recebemos um pedido para repor a password da sua conta.</p>"
        "<p>Para escolher uma nova password, abra esta ligação (válida durante 60 minutos):</p>"
        f'<p><a href="{safe_link}">Escolher uma nova password</a></p>'
        "<p>Se não fez este pedido, ignore este email: a sua password mantém-se.</p>"
        f"{SIGN_OFF_HTML}"
    )
    return EmailMessage(to=to, subject=subject, html_body=_branded(html_body), text_body=text_body)


def set_password_email(*, to: str, link: str) -> EmailMessage:
    """An account an operator created without a password (G04): the same link,
    worded as a welcome rather than a recovery."""
    subject = f"Defina a sua password — {BRAND_NAME}"
    text_body = (
        f"Foi criada uma conta {BRAND_NAME} para si com este email.\n\n"
        "Para definir a sua password e começar a reservar, abra esta ligação "
        "(válida durante 60 minutos):\n"
        f"{link}\n\n"
        "Se a ligação expirar, pode pedir uma nova em "
        f"{settings.FRONTEND_URL}/forgot-password\n\n"
        f"{SIGN_OFF_TEXT}"
    )
    safe_link = escape(link, quote=True)
    html_body = (
        f"<p>Foi criada uma conta {escape(BRAND_NAME)} para si com este email.</p>"
        "<p>Para definir a sua password e começar a reservar, abra esta ligação "
        "(válida durante 60 minutos):</p>"
        f'<p><a href="{safe_link}">Definir a minha password</a></p>'
        "<p>Se a ligação expirar, pode pedir uma nova em "
        f'<a href="{escape(settings.FRONTEND_URL, quote=True)}/forgot-password">'
        f"{escape(settings.FRONTEND_URL)}/forgot-password</a>.</p>"
        f"{SIGN_OFF_HTML}"
    )
    return EmailMessage(to=to, subject=subject, html_body=_branded(html_body), text_body=text_body)


def invoice_available_email(
    *, to: str, number: str, issued_at: date, amount: Decimal, has_pdf: bool
) -> EmailMessage:
    """ "Fatura disponível" (I08): the operator registered an invoice issued
    to the customer; the customer finds it — and the PDF, when there is
    one — on their billing page. No attachment: the PDF stays behind the
    sign-in."""
    link = f"{settings.FRONTEND_URL}/dashboard/billing"
    when = issued_at.strftime("%d/%m/%Y")
    amount_str = f"{amount:.2f}".replace(".", ",") + " €"
    where = (
        "Pode consultar e transferir o PDF na sua área de faturação"
        if has_pdf
        else "Pode consultá-la na sua área de faturação"
    )
    subject = f"Fatura {number} disponível — {BRAND_NAME}"
    text_body = (
        f"Foi emitida a fatura {number}, de {when}, no valor de {amount_str}.\n\n"
        f"{where}: {link}\n\n"
        f"Obrigado por escolher o {BRAND_NAME}.\n\n" + SIGN_OFF_TEXT
    )
    html_body = (
        f"<p>Foi emitida a fatura <strong>{escape(number)}</strong>, de {when}, "
        f"no valor de <strong>{escape(amount_str)}</strong>.</p>"
        f'<p>{escape(where)}: <a href="{escape(link)}">{escape(link)}</a></p>'
        f"<p>Obrigado por escolher o {escape(BRAND_NAME)}.</p>" + SIGN_OFF_HTML
    )
    return EmailMessage(to=to, subject=subject, html_body=_branded(html_body), text_body=text_body)


def test_email(*, to: str) -> EmailMessage:
    """The operator's own test message (B61): short, formal, and saying
    which gateway sent it, so a stub-mode send is recognisable as such."""
    if settings.EMAIL_MODE == STUB_MODE:
        mode_line = (
            "Este envio foi feito em modo de teste: o email ficou registado nesta "
            "máquina e não saiu para a Internet."
        )
    else:
        mode_line = "Este envio foi feito pelo fornecedor de email configurado."
    subject = f"Email de teste — {BRAND_NAME}"
    text_body = (
        f"Este é um email de teste enviado a partir do painel de administração do "
        f"{BRAND_NAME}.\n\n"
        f"{mode_line}\n\n"
        "Se recebeu esta mensagem na sua caixa de correio, o envio de emails está a funcionar."
    )
    html_body = (
        f"<p>Este é um email de teste enviado a partir do painel de administração do "
        f"{escape(BRAND_NAME)}.</p>"
        f"<p>{escape(mode_line)}</p>"
        "<p>Se recebeu esta mensagem na sua caixa de correio, o envio de emails está a "
        "funcionar.</p>"
    )
    return EmailMessage(to=to, subject=subject, html_body=_branded(html_body), text_body=text_body)


# ─── Delivery failures, visible to the operator (B61) ───────────────────────


@dataclass(frozen=True)
class DeliveryFailure:
    at: datetime
    to: str
    subject: str
    error: str


# Process-local and bounded: the last 20 failures, newest last. No queue means
# no durable record either (O01); this is what an operator can see today.
RECENT_FAILURES_KEPT = 20
recent_failures: deque[DeliveryFailure] = deque(maxlen=RECENT_FAILURES_KEPT)

_SECRET = re.compile(r"(?i)(bearer\s+)\S+|re_[A-Za-z0-9_]+")


def sanitise_provider_error(text: str) -> str:
    """A provider's message without anything that looks like a credential."""
    return _SECRET.sub(r"\1[redacted]", text).strip() or "sem detalhe"


def record_failure(message: EmailMessage, error: Exception) -> DeliveryFailure:
    failure = DeliveryFailure(
        at=datetime.now(UTC),
        to=message.to,
        subject=message.subject,
        error=sanitise_provider_error(str(error) or error.__class__.__name__),
    )
    recent_failures.append(failure)
    return failure


def email_status() -> dict:
    """The gateway's state for `GET /admin/email/status`: never the key."""
    return {
        "mode": settings.EMAIL_MODE,
        "from_address": settings.EMAIL_FROM_ADDRESS,
        "support_inbox": settings.SUPPORT_INBOX_EMAIL,
        "test_hooks_enabled": settings.TEST_HOOKS_ENABLED
        and settings.EMAIL_MODE == STUB_MODE
        and settings.APP_ENV != "production",
        "recent_failures": [
            {"at": f.at, "to": f.to, "subject": f.subject, "error": f.error}
            for f in reversed(recent_failures)
        ],
    }


def describe_mode() -> str:
    """The one startup line (B61): which gateway, from whom."""
    if settings.EMAIL_MODE == STUB_MODE:
        return (
            f"Email mode=stub from={settings.EMAIL_FROM_ADDRESS!r}: messages are kept on "
            "this machine (STUB EMAIL lines below; GET /__test__/emails when the test "
            "hooks are on) and never leave it"
        )
    if settings.EMAIL_MODE == SES_MODE:
        return (
            f"Email mode=ses from={settings.EMAIL_FROM_ADDRESS!r}: sending through Amazon SES "
            f"in {settings.AWS_REGION} with the environment's credentials"
        )
    return f"Email mode=live from={settings.EMAIL_FROM_ADDRESS!r}: sending through Resend"


# ─── Queueing ───────────────────────────────────────────────────────────────


async def _deliver(gateway: EmailGateway, message: EmailMessage) -> None:
    try:
        await gateway.send(message)
    except Exception as exc:
        # No real queue means no retry either — a real broker would redrive
        # this. Logging is the honest floor for a "queue" that is a single
        # in-process background task; the ring buffer (B61) is what the
        # operator sees of it. Any exception, not only the provider's: a
        # failure of ours must not vanish into the task either.
        record_failure(message, exc)
        logger.exception("Failed to deliver email to %s (%s)", message.to, message.subject)


def enqueue_email(
    background_tasks: BackgroundTasks, gateway: EmailGateway, message: EmailMessage
) -> None:
    """Schedule `message` for delivery without blocking the response."""
    background_tasks.add_task(_deliver, gateway, message)


# ─── Mode selection ─────────────────────────────────────────────────────────


def validate_email_settings() -> None:
    """Fail loudly on an unusable email configuration.

    Called at import time so a live deployment missing its Resend key dies
    at boot instead of quietly running on the stub.
    """
    mode = settings.EMAIL_MODE
    if mode not in (STUB_MODE, LIVE_MODE, SES_MODE):
        raise EmailNotConfiguredError(
            f"EMAIL_MODE must be '{STUB_MODE}', '{SES_MODE}' or '{LIVE_MODE}', got {mode!r}"
        )
    if mode == STUB_MODE:
        return
    if mode == SES_MODE:
        if not (settings.AWS_REGION or "").strip():
            raise EmailNotConfiguredError(
                f"EMAIL_MODE={SES_MODE} but AWS_REGION is not set (the region of the SES identity)"
            )
        return
    if not settings.RESEND_API_KEY:
        raise EmailNotConfiguredError(f"EMAIL_MODE={LIVE_MODE} but RESEND_API_KEY is not set")


@cache
def _build_gateway(
    mode: str, api_key: str | None, from_address: str, region: str | None
) -> EmailGateway:
    if mode == LIVE_MODE:
        return ResendEmailGateway(api_key=api_key, from_address=from_address)
    if mode == SES_MODE:
        return SesEmailGateway(from_address=from_address, region=region or "")
    return StubEmailGateway()


def get_email_gateway() -> EmailGateway:
    """FastAPI dependency returning the configured gateway."""
    validate_email_settings()
    return _build_gateway(
        settings.EMAIL_MODE,
        settings.RESEND_API_KEY,
        settings.EMAIL_FROM_ADDRESS,
        settings.AWS_REGION,
    )


validate_email_settings()
