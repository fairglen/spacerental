"""Render the emails to files, to look at them without sending any (U09).

    python -m app.email_preview <directory>

writes one `<name>.<locale>.html` and one `.txt` per message from fixed sample
data — no database, no gateway, no network: the booking confirmation, its
"alterada" variant and the cancellation in every supported language, and the
Portuguese-only messages that share the same shell. Open the HTML in a
browser (or send it to yourself from a mail client) to judge a template
change; `docs/ui-evidence/U09/` holds the set this was introduced with.
"""

import sys
import uuid
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path

from app import email
from app.i18n import SUPPORTED_LOCALES

_START = datetime(2026, 11, 17, 10, 0, tzinfo=UTC)
_END = _START + timedelta(hours=2)
_TO = "cliente@example.com"
_LOCATION = email.EmailLocation(
    lines=("Rua 12 de Julho de 1997 5, Loja 1", "2745-841 Queluz"),
    directions_url="https://www.google.com/maps/dir/?api=1&destination=38.755723,-9.279799",
)
_BOOKING = {
    "to": _TO,
    "space_name": "FlowSpace",
    "room_name": "Sala Calma",
    "start_time": _START,
    "end_time": _END,
}


def render_all() -> dict[str, email.EmailMessage]:
    """Every previewed message, keyed by `<name>.<locale>`."""
    messages: dict[str, email.EmailMessage] = {}
    for locale in SUPPORTED_LOCALES:
        messages[f"booking-confirmed.{locale}"] = email.booking_confirmation_email(
            **_BOOKING, location=_LOCATION, locale=locale
        )
        messages[f"booking-changed.{locale}"] = email.booking_confirmation_email(
            **_BOOKING, changed=True, location=_LOCATION, locale=locale
        )
        messages[f"booking-cancelled.{locale}"] = email.booking_cancellation_email(
            **_BOOKING,
            credit_hours=Decimal("2.00"),
            credit_expires_at=_START + timedelta(days=365),
            locale=locale,
        )
    link = "https://app.example.com/reset-password/sample-token"
    messages["password-reset.pt"] = email.password_reset_email(to=_TO, link=link)
    messages["set-password.pt"] = email.set_password_email(to=_TO, link=link)
    messages["invoice-available.pt"] = email.invoice_available_email(
        to=_TO,
        number="FT 2026/118",
        issued_at=date(2026, 11, 2),
        amount=Decimal("88.00"),
        has_pdf=True,
    )
    messages["support-received.pt"] = email.support_request_received_email(
        to=_TO,
        reference="3F9A12BC",
        category="booking",
        message="Reservei a Sala Calma para terça-feira e precisava de trocar para quarta.",
        booking_summary="terça-feira, 17 de novembro de 2026, 10:00 às 12:00",
    )
    messages["support-inbox.pt"] = email.support_request_email(
        request_id=uuid.UUID("3f9a12bc-0000-4000-8000-000000000000"),
        category="booking",
        message="Reservei a Sala Calma para terça-feira e precisava de trocar para quarta.",
        contact_email=_TO,
        context={"page_url": "https://app.example.com/dashboard", "viewport": "390x844"},
        user_id=None,
        booking_id=None,
    )
    messages["test-email.pt"] = email.test_email(to=_TO)
    return messages


def write_all(directory: Path) -> list[Path]:
    directory.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []
    for name, message in render_all().items():
        for suffix, body in ((".html", message.html_body), (".txt", message.text_body)):
            path = directory / f"{name}{suffix}"
            path.write_text(body, encoding="utf-8")
            written.append(path)
    return written


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("usage: python -m app.email_preview <directory>")
    for path in write_all(Path(sys.argv[1])):
        print(path)
