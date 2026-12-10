"""Epic 4 — email notifications go through a queue, never synchronously.

Confirmation and cancellation both enqueue onto the same StubEmailGateway
used by EMAIL_MODE=stub in dev; `.sent` is the observable side effect these
tests assert against instead of a Resend dashboard or a mock of the whole
system.
"""

import re
import uuid
from datetime import UTC, datetime, time, timedelta
from decimal import Decimal
from types import SimpleNamespace

import pytest
from app.config import BRAND_NAME, settings
from app.email import (
    SIGN_OFF_HTML,
    SIGN_OFF_TEXT,
    EmailLocation,
    EmailNotConfiguredError,
    _branded,
    booking_cancellation_email,
    booking_confirmation_email,
    password_reset_email,
    space_location,
    support_request_email,
    validate_email_settings,
)
from app.models.booking import Booking, BookingStatus, PaymentMethod
from app.payments import CheckoutKind

from tests.conftest import checkout_completed_event

WEBHOOK_URL = "/api/v1/webhooks/stripe"


def _future_slot(duration_hours: int = 2):
    today = datetime.now(tz=UTC).date()
    days_ahead = (0 - today.weekday()) % 7 or 7
    start = datetime.combine(today + timedelta(days=days_ahead + 7), time(10, 0), tzinfo=UTC)
    return start, start + timedelta(hours=duration_hours)


async def _create_pending_booking(client, auth_headers, room) -> dict:
    start, end = _future_slot()
    resp = await client.post(
        "/api/v1/bookings",
        json={
            "room_id": str(room.id),
            "start_time": start.isoformat(),
            "end_time": end.isoformat(),
        },
        headers=auth_headers,
    )
    assert resp.status_code == 201, resp.text
    booking = resp.json()["booking"]
    assert booking["status"] == "pending"
    return booking


class TestEmailContentTemplates:
    """Unit — pure content builders, no I/O."""

    def test_confirmation_email_is_portuguese_and_has_cancel_link(self):
        start = datetime(2026, 10, 8, 10, 0, tzinfo=UTC)  # a Thursday
        end = start + timedelta(hours=2)
        message = booking_confirmation_email(
            to="cliente@example.com",
            space_name="Espaço Central",
            room_name="Sala A",
            start_time=start,
            end_time=end,
        )
        assert message.to == "cliente@example.com"
        assert "confirmada" in message.subject.lower()
        assert "Sala A" in message.text_body
        assert "Espaço Central" in message.text_body
        assert "quinta-feira" in message.text_body
        assert f"{settings.FRONTEND_URL}/dashboard" in message.text_body
        assert f"{settings.FRONTEND_URL}/dashboard" in message.html_body

    def test_customer_emails_sign_off_with_the_brand_and_the_support_forward_does_not(self):
        """W02: the customer sees "A equipa FlowSpace"; the internal forward has no sign-off."""
        start = datetime(2026, 10, 8, 10, 0, tzinfo=UTC)
        end = start + timedelta(hours=2)
        kwargs = {
            "to": "c@example.com",
            "space_name": "E",
            "room_name": "R",
            "start_time": start,
            "end_time": end,
        }
        for message in (booking_confirmation_email(**kwargs), booking_cancellation_email(**kwargs)):
            assert f"A equipa {BRAND_NAME}" in message.text_body
            assert f"A equipa {BRAND_NAME}" in message.html_body
            assert "EspaçoHora" not in message.text_body + message.html_body
        forward = support_request_email(
            request_id=uuid.uuid4(),
            category="other",
            message="m",
            contact_email="c@example.com",
            context={},
            user_id=None,
            booking_id=None,
        )
        assert "A equipa" not in forward.text_body
        assert "Responda a este email" in forward.text_body  # W05d: formal register
        assert "Responde a este email" not in forward.text_body + forward.html_body

    def test_every_html_email_closes_with_the_small_logo_in_the_signature(self):
        """U09 (B50 had every email open with it, 200 px wide): the logo is the
        last thing in the message, 120 px wide, an absolute URL on the frontend,
        alt FlowSpace — directly under "A equipa FlowSpace" in a customer
        email. The text part has none."""
        start = datetime(2026, 10, 8, 10, 0, tzinfo=UTC)
        kwargs = {
            "to": "c@example.com",
            "space_name": "E",
            "room_name": "R",
            "start_time": start,
            "end_time": start + timedelta(hours=1),
        }
        logo = f"{settings.FRONTEND_URL}/brand/logo-email.png"
        customer = (
            booking_confirmation_email(**kwargs),
            booking_cancellation_email(**kwargs),
            password_reset_email(to="c@example.com", link="https://app.example/reset/x"),
        )
        forward = support_request_email(
            request_id=uuid.uuid4(),
            category="other",
            message="m",
            contact_email="c@example.com",
            context={},
            user_id=None,
            booking_id=None,
        )
        for message in (*customer, forward):
            html = message.html_body
            assert html.count("<img ") == 1
            assert f'<img src="{logo}" width="120" height="109" alt="{BRAND_NAME}"' in html
            # Only the shell's closing tags come after it: no text, no markup
            # of the message itself.
            assert re.sub(r"<[^>]+>", "", html[html.index("<img ") :]) == ""
            assert logo not in message.text_body
        for message in customer:
            assert f"A equipa {BRAND_NAME}</p><img " in message.html_body

    def test_every_html_email_is_a_600px_table_with_inline_styles(self):
        """U09: what Gmail, Outlook and Apple Mail all lay out — a document, a
        presentation table at most 600 px wide (a fixed 600 for Outlook), inline
        styles, and a dark palette for the clients that ask for one."""
        html = password_reset_email(to="c@example.com", link="https://app.example/x").html_body
        assert html.startswith("<!DOCTYPE html>")
        assert '<html lang="pt">' in html
        assert html.rstrip().endswith("</body></html>")
        assert 'role="presentation"' in html
        assert "max-width:600px" in html
        assert '<!--[if mso]><table role="presentation" width="600"' in html
        assert '<meta name="color-scheme" content="light dark" />' in html
        assert "prefers-color-scheme:dark" in html
        # The card cell carries the typography inline; no class is needed to read it.
        assert re.search(r'<td class="fs-pad fs-text"[^>]*style="[^"]*font-family:', html)

    def test_the_shell_keeps_its_name_and_signature_for_other_templates(self):
        """`_branded(html_body)` and the two sign-off constants are what every
        template (and any module that adds one) builds on."""
        html = _branded("<p>Olá</p>" + SIGN_OFF_HTML)
        assert html.index("<p>Olá</p>") < html.index("A equipa") < html.index("<img ")
        assert f"Até breve,\nA equipa {BRAND_NAME}\n" == SIGN_OFF_TEXT
        assert f"Até breve,<br />A equipa {BRAND_NAME}" in SIGN_OFF_HTML
        assert '<html lang="en">' in _branded("<p>Hello</p>", lang="en")

    def test_cancellation_email_is_portuguese(self):
        start = datetime(2026, 10, 8, 10, 0, tzinfo=UTC)
        end = start + timedelta(hours=2)
        message = booking_cancellation_email(
            to="cliente@example.com",
            space_name="Espaço Central",
            room_name="Sala A",
            start_time=start,
            end_time=end,
        )
        assert "cancelada" in message.subject.lower()
        assert "Sala A" in message.text_body
        assert f"{settings.FRONTEND_URL}/spaces" in message.text_body


QUELUZ = SimpleNamespace(
    address="Rua 12 de Julho de 1997 5, Loja 1",
    postal_code="2745-841",
    city="Queluz",
    latitude=Decimal("38.755723"),
    longitude=Decimal("-9.279799"),
)
DIRECTIONS = "https://www.google.com/maps/dir/?api=1&destination=38.755723,-9.279799"


def _booking_kwargs(**overrides) -> dict:
    start = datetime(2026, 10, 8, 10, 0, tzinfo=UTC)  # a Thursday, 11:00 in Lisbon
    return {
        "to": "cliente@example.com",
        "space_name": "Central",
        "room_name": "Sala A",
        "start_time": start,
        "end_time": start + timedelta(hours=2),
        **overrides,
    }


class TestBookingEmailRedesign:
    """Unit — the confirmation and cancellation as redesigned in U09."""

    def test_confirmation_leads_with_a_heading_and_one_line_then_the_summary(self):
        message = booking_confirmation_email(**_booking_kwargs(), location=space_location(QUELUZ))
        html = message.html_body
        order = [
            html.index("<h1 "),
            html.index("Está tudo pronto. Estes são os dados da sua reserva:"),
            html.index('class="fs-summary"'),
            html.index(">Morada</p>"),
            html.index(">Cancelar reserva</a>"),
            html.index("A equipa"),
            html.index("<img "),
        ]
        assert order == sorted(order)
        assert ">Reserva confirmada</h1>" in html
        # A summary block, not a bullet list.
        assert "<ul>" not in html and "<li>" not in html
        for label, value in (
            ("Espaço", "Central"),
            ("Sala", "Sala A"),
            ("Data", "quinta-feira, 8 de outubro de 2026"),
            ("Horário", "11:00 às 13:00"),
        ):
            assert re.search(rf"<td[^>]*>{label}</td><td[^>]*>{re.escape(value)}</td>", html)
            assert f"{label}: {value}\n" in message.text_body

    def test_confirmation_shows_the_space_address_with_a_directions_link(self):
        location = space_location(QUELUZ)
        assert location == EmailLocation(
            lines=("Rua 12 de Julho de 1997 5, Loja 1", "2745-841 Queluz"),
            directions_url=DIRECTIONS,
        )
        message = booking_confirmation_email(**_booking_kwargs(), location=location)
        assert "Rua 12 de Julho de 1997 5, Loja 1<br />2745-841 Queluz" in message.html_body
        assert f'<a href="{DIRECTIONS.replace("&", "&amp;")}"' in message.html_body
        assert ">Como chegar</a>" in message.html_body
        assert (
            "Morada: Rua 12 de Julho de 1997 5, Loja 1, 2745-841 Queluz\n"
            f"Como chegar: {DIRECTIONS}\n"
        ) in message.text_body

    def test_confirmation_without_a_location_has_no_address_block(self):
        message = booking_confirmation_email(**_booking_kwargs())
        assert "Morada" not in message.html_body + message.text_body
        assert "Como chegar" not in message.html_body + message.text_body

    @pytest.mark.parametrize(
        ("space", "expected"),
        [
            # No coordinates: a search for the address, as the app's "Como chegar".
            (
                {"address": " Rua A 1 ", "postal_code": "1000-001", "city": "Lisboa"},
                EmailLocation(
                    lines=("Rua A 1", "1000-001 Lisboa"),
                    directions_url=(
                        "https://www.google.com/maps/search/?api=1"
                        "&query=Rua%20A%201%2C%201000-001%20Lisboa"
                    ),
                ),
            ),
            # Only a city.
            (
                {"city": "Lisboa"},
                EmailLocation(
                    lines=("Lisboa",),
                    directions_url="https://www.google.com/maps/search/?api=1&query=Lisboa",
                ),
            ),
            # Only a point.
            (
                {"latitude": Decimal("38.700000"), "longitude": Decimal("-9.100000")},
                EmailLocation(
                    lines=(),
                    directions_url=(
                        "https://www.google.com/maps/dir/?api=1&destination=38.700000,-9.100000"
                    ),
                ),
            ),
            # Half a point is not a place (the API refuses it too): the address.
            (
                {"address": "Rua A 1", "latitude": Decimal("38.7")},
                EmailLocation(
                    lines=("Rua A 1",),
                    directions_url="https://www.google.com/maps/search/?api=1&query=Rua%20A%201",
                ),
            ),
            # Nothing at all: no block.
            ({}, None),
            ({"address": "  ", "city": ""}, None),
        ],
    )
    def test_space_location_follows_the_apps_rules(self, space, expected):
        columns = {
            "address": None,
            "postal_code": None,
            "city": None,
            "latitude": None,
            "longitude": None,
        }
        assert space_location(SimpleNamespace(**{**columns, **space})) == expected

    def test_cancelar_reserva_is_a_secondary_action_below_the_details(self):
        html = booking_confirmation_email(**_booking_kwargs()).html_body
        cancel = f'<a href="{settings.FRONTEND_URL}/dashboard"'
        assert html.count(cancel) == 1
        # Outlined, not filled: a bordered cell around a brand-coloured link,
        # after a rule and the line that says what it is for.
        assert re.search(
            r'<td class="fs-button" style="border:1px solid #3d7a5e;[^"]*">'
            + re.escape(cancel)
            + r'[^>]*style="color:#3d7a5e;text-decoration:none">Cancelar reserva</a>',
            html,
        )
        assert html.index("border-top:1px solid") < html.index("até 24 horas antes do início")
        assert html.index("até 24 horas antes do início") < html.index(cancel)
        assert "background-color:#3d7a5e" not in html

    def test_confirmation_in_english(self):
        message = booking_confirmation_email(
            **_booking_kwargs(), location=space_location(QUELUZ), locale="en"
        )
        assert message.subject == "Booking confirmed — Sala A"
        assert '<html lang="en">' in message.html_body
        for text in (
            "Booking confirmed",
            "You're all set. Here are your booking details:",
            "Thursday, 8 October 2026",
            "11:00 to 13:00",
            "Get directions",
        ):
            assert text.replace("'", "&#x27;") in message.html_body
            assert text in message.text_body
        assert ">Cancel booking</a>" in message.html_body
        assert "You can cancel this booking (up to 24 hours before the start)" in message.text_body
        assert f"See you soon,<br />The {BRAND_NAME} team" in message.html_body
        assert f"See you soon,\nThe {BRAND_NAME} team\n" in message.text_body
        # None of the Portuguese copy leaks into it.
        both = message.html_body + message.text_body
        for portuguese in ("Reserva", "Espaço", "Horário", "Morada", "Até breve", "às"):
            assert portuguese not in both

    def test_the_changed_variant_in_both_languages(self):
        portuguese = booking_confirmation_email(**_booking_kwargs(), changed=True)
        assert portuguese.subject == "Reserva alterada — Sala A"
        assert ">Reserva alterada</h1>" in portuguese.html_body
        assert "A sua reserva foi alterada. Estes são os novos dados:" in portuguese.text_body
        english = booking_confirmation_email(**_booking_kwargs(), changed=True, locale="en")
        assert english.subject == "Booking changed — Sala A"
        assert ">Booking changed</h1>" in english.html_body
        assert "Your booking has been changed. These are the new details:" in english.text_body

    def test_cancellation_shares_the_layout_and_exists_in_english(self):
        credit = {
            "credit_hours": Decimal("2.00"),
            "credit_expires_at": datetime(2027, 10, 8, 10, 0, tzinfo=UTC),
        }
        portuguese = booking_cancellation_email(**_booking_kwargs(), **credit)
        assert ">Reserva cancelada</h1>" in portuguese.html_body
        assert 'class="fs-summary"' in portuguese.html_body
        assert "<li>" not in portuguese.html_body
        assert (
            "As 2 horas pagas ficaram no seu banco de horas, válidas até 8 de outubro de 2027."
            in portuguese.text_body
        )
        assert ">Fazer nova reserva</a>" in portuguese.html_body

        english = booking_cancellation_email(**_booking_kwargs(), **credit, locale="en")
        assert english.subject == "Booking cancelled — Sala A"
        assert ">Booking cancelled</h1>" in english.html_body
        assert (
            "The 2 hours you paid for are now in your hour bank, valid until 8 October 2027."
            in english.text_body
        )
        assert f'<a href="{settings.FRONTEND_URL}/dashboard"' in english.html_body
        assert ">Make a new booking</a>" in english.html_body
        assert f"{settings.FRONTEND_URL}/spaces" in english.text_body
        one_hour = booking_cancellation_email(
            **_booking_kwargs(), **{**credit, "credit_hours": Decimal("1.00")}, locale="en"
        )
        assert "The 1 hour you paid for" in one_hour.text_body

    def test_an_unknown_locale_is_portuguese_not_an_error(self):
        for locale in ("fr", "", "EN", None):
            message = booking_confirmation_email(**_booking_kwargs(), locale=locale)
            assert message.subject == "Reserva confirmada — Sala A"

    def test_both_booking_emails_escape_every_interpolated_value(self):
        """S10: the cancellation used to put operator-typed names into its HTML
        unescaped while the confirmation escaped them. One summary block now
        builds both; the confirmation stays covered as the control."""
        hostile = "<img src=x onerror=alert(1)>"
        kwargs = _booking_kwargs(space_name=hostile, room_name=hostile)
        location = EmailLocation(lines=(hostile,), directions_url='https://maps.example/?q="><b>')
        for locale in ("pt", "en"):
            for message in (
                booking_confirmation_email(**kwargs, location=location, locale=locale),
                booking_cancellation_email(**kwargs, locale=locale),
            ):
                assert hostile not in message.html_body
                assert "&lt;img src=x onerror=alert(1)&gt;" in message.html_body
                assert '"><b>' not in message.html_body
                # The text part is plain text: nothing to escape, nothing lost.
                assert hostile in message.text_body


class TestEmailSettingsValidation:
    """Unit — live mode never degrades to the stub (mirrors payments)."""

    def test_stub_mode_needs_no_credentials(self, monkeypatch):
        monkeypatch.setattr(settings, "EMAIL_MODE", "stub")
        monkeypatch.setattr(settings, "RESEND_API_KEY", None)
        validate_email_settings()

    def test_live_mode_without_key_raises(self, monkeypatch):
        monkeypatch.setattr(settings, "EMAIL_MODE", "live")
        monkeypatch.setattr(settings, "RESEND_API_KEY", None)
        with pytest.raises(EmailNotConfiguredError):
            validate_email_settings()

    def test_unknown_mode_raises(self, monkeypatch):
        monkeypatch.setattr(settings, "EMAIL_MODE", "sandbox")
        with pytest.raises(EmailNotConfiguredError):
            validate_email_settings()

    # "ses" is the third mode since E20: tests/test_email_ses.py.


class TestBookingConfirmationEmail:
    """Integration — both paths that confirm a booking enqueue a message."""

    async def test_webhook_confirmation_sends_email(
        self, client, auth_headers, test_room, test_member, payments, emails
    ):
        booking = await _create_pending_booking(client, auth_headers, test_room)
        payload = checkout_completed_event(
            session_id=f"cs_stub_{uuid.UUID(booking['id']).hex}",
            kind=CheckoutKind.booking,
            reference_id=booking["id"],
            org_id=test_room.org_id,
        )

        resp = await client.post(
            WEBHOOK_URL,
            content=payload,
            headers={"Stripe-Signature": payments.sign_payload(payload)},
        )
        assert resp.status_code == 200, resp.text
        assert resp.json()["handled"] is True

        assert len(emails.sent) == 1
        sent = emails.sent[0]
        assert sent.to == "user@test.com"
        assert test_room.name in sent.text_body
        assert "confirmada" in sent.subject.lower()

    async def test_admin_direct_confirm_sends_email(
        self, client, admin_headers, db_session, test_org, test_room, admin_user, emails
    ):
        start, end = _future_slot()
        booking = Booking(
            org_id=test_org.id,
            room_id=test_room.id,
            user_id=admin_user.id,
            start_time=start,
            end_time=end,
            duration_hours=Decimal("2.00"),
            total_amount=Decimal("22.00"),
            status=BookingStatus.pending,
            payment_method=PaymentMethod.hourly,
        )
        db_session.add(booking)
        await db_session.commit()
        await db_session.refresh(booking)

        resp = await client.put(
            f"/api/v1/admin/bookings/{booking.id}",
            params={"org_id": str(test_org.id)},
            json={"status": "confirmed"},
            headers=admin_headers,
        )
        assert resp.status_code == 200, resp.text

        assert len(emails.sent) == 1
        sent = emails.sent[0]
        assert sent.to == admin_user.email
        assert "confirmada" in sent.subject.lower()

    async def test_admin_confirming_already_confirmed_booking_does_not_resend(
        self, client, admin_headers, db_session, test_org, test_room, admin_user, emails
    ):
        from app.models.booking import Booking, BookingStatus, PaymentMethod

        start, end = _future_slot()
        booking = Booking(
            org_id=test_org.id,
            room_id=test_room.id,
            user_id=admin_user.id,
            start_time=start,
            end_time=end,
            duration_hours=Decimal("2.00"),
            total_amount=Decimal("22.00"),
            status=BookingStatus.confirmed,
            payment_method=PaymentMethod.hourly,
        )
        db_session.add(booking)
        await db_session.commit()
        await db_session.refresh(booking)

        resp = await client.put(
            f"/api/v1/admin/bookings/{booking.id}",
            params={"org_id": str(test_org.id)},
            json={"status": "confirmed"},
            headers=admin_headers,
        )
        assert resp.status_code == 200, resp.text
        assert emails.sent == []


class TestBookingCancellationEmail:
    """Integration — both paths that cancel a booking enqueue a message."""

    async def test_user_cancel_sends_email(
        self, client, auth_headers, db_session, test_org, test_room, test_user, test_member, emails
    ):
        from app.models.booking import Booking, BookingStatus, PaymentMethod

        start, end = _future_slot()
        start += timedelta(days=3)  # comfortably more than 24h out
        end += timedelta(days=3)
        booking = Booking(
            org_id=test_org.id,
            room_id=test_room.id,
            user_id=test_user.id,
            start_time=start,
            end_time=end,
            duration_hours=Decimal("2.00"),
            total_amount=Decimal("22.00"),
            status=BookingStatus.confirmed,
            payment_method=PaymentMethod.hourly,
        )
        db_session.add(booking)
        await db_session.commit()
        await db_session.refresh(booking)

        resp = await client.delete(f"/api/v1/bookings/{booking.id}", headers=auth_headers)
        assert resp.status_code == 204, resp.text

        assert len(emails.sent) == 1
        sent = emails.sent[0]
        assert sent.to == test_user.email
        assert test_room.name in sent.text_body
        assert "cancelada" in sent.subject.lower()

    async def test_admin_cancel_sends_email(
        self, client, admin_headers, db_session, test_org, test_room, admin_user, emails
    ):
        from app.models.booking import Booking, BookingStatus, PaymentMethod

        start, end = _future_slot()
        booking = Booking(
            org_id=test_org.id,
            room_id=test_room.id,
            user_id=admin_user.id,
            start_time=start,
            end_time=end,
            duration_hours=Decimal("2.00"),
            total_amount=Decimal("22.00"),
            status=BookingStatus.confirmed,
            payment_method=PaymentMethod.hourly,
        )
        db_session.add(booking)
        await db_session.commit()
        await db_session.refresh(booking)

        resp = await client.put(
            f"/api/v1/admin/bookings/{booking.id}",
            params={"org_id": str(test_org.id)},
            json={"status": "cancelled"},
            headers=admin_headers,
        )
        assert resp.status_code == 200, resp.text

        assert len(emails.sent) == 1
        sent = emails.sent[0]
        assert sent.to == admin_user.email
        assert "cancelada" in sent.subject.lower()


class TestEmailPreview:
    """Unit — `python -m app.email_preview` renders every template from sample data."""

    def test_writes_an_html_and_a_text_file_per_message(self, tmp_path):
        from app.email_preview import render_all, write_all

        messages = render_all()
        for name in ("booking-confirmed", "booking-changed", "booking-cancelled"):
            assert {f"{name}.pt", f"{name}.en"} <= set(messages)
        written = write_all(tmp_path)
        assert {path.name for path in written} == {
            f"{name}{suffix}" for name in messages for suffix in (".html", ".txt")
        }
        html = (tmp_path / "booking-confirmed.en.html").read_text(encoding="utf-8")
        assert html.startswith("<!DOCTYPE html>")
        assert ">Booking confirmed</h1>" in html
        text = (tmp_path / "booking-confirmed.pt.txt").read_text(encoding="utf-8")
        assert "Morada: Rua 12 de Julho de 1997 5, Loja 1, 2745-841 Queluz" in text
