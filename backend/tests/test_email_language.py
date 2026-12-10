"""U09 — which language a booking email is written in, on every send path.

Nothing stores a customer's language. The app's API client sends the UI
locale as `Accept-Language`; a customer's own request decides the language of
what it sends, the Checkout Session carries it to the webhook that sends the
confirmation later, and an operator's action is Portuguese.
"""

import uuid
from datetime import UTC, datetime, time, timedelta
from decimal import Decimal

import pytest
from app.i18n import DEFAULT_LOCALE, SUPPORTED_LOCALES, normalize_locale, request_locale
from app.models.booking import Booking, BookingStatus, PaymentMethod
from app.models.package import Package, PurchaseStatus, UserPackagePurchase
from app.payments import CheckoutKind, StripeGateway
from app.routers import checkout_stub
from starlette.requests import Request

from tests.conftest import checkout_completed_event

API = "/api/v1"
WEBHOOK_URL = f"{API}/webhooks/stripe"
ENGLISH = {"Accept-Language": "en"}
PORTUGUESE = {"Accept-Language": "pt"}


def _slot(hours: int = 2) -> tuple[datetime, datetime]:
    """A Monday morning two to three weeks out: open, bookable, cancellable."""
    today = datetime.now(tz=UTC).date()
    days_ahead = (0 - today.weekday()) % 7 or 7
    start = datetime.combine(today + timedelta(days=days_ahead + 7), time(10, 0), tzinfo=UTC)
    return start, start + timedelta(hours=hours)


async def _book(client, headers, room, *, method: str = "hourly") -> dict:
    start, end = _slot()
    resp = await client.post(
        f"{API}/bookings",
        json={
            "room_id": str(room.id),
            "start_time": start.isoformat(),
            "end_time": end.isoformat(),
            "payment_method": method,
        },
        headers=headers,
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


async def _give_hours(db_session, org, user) -> None:
    package = Package(org_id=org.id, name="Pack", hours=10, price=Decimal("99.00"))
    db_session.add(package)
    await db_session.flush()
    now = datetime.now(tz=UTC)
    db_session.add(
        UserPackagePurchase(
            user_id=user.id,
            package_id=package.id,
            org_id=org.id,
            hours_total=Decimal(10),
            hours_used=Decimal(0),
            hours_remaining=Decimal(10),
            purchased_at=now,
            expires_at=now + timedelta(days=30),
            status=PurchaseStatus.active,
        )
    )
    await db_session.commit()


async def _booking_row(
    db_session, org, room, user, status: BookingStatus = BookingStatus.confirmed
) -> Booking:
    start, end = _slot()
    booking = Booking(
        org_id=org.id,
        room_id=room.id,
        user_id=user.id,
        start_time=start,
        end_time=end,
        duration_hours=Decimal("2.00"),
        total_amount=Decimal("22.00"),
        status=status,
        payment_method=PaymentMethod.hourly,
    )
    db_session.add(booking)
    await db_session.commit()
    await db_session.refresh(booking)
    return booking


def _session_id(booking: dict) -> str:
    return f"cs_stub_{uuid.UUID(booking['id']).hex}"


class TestLocaleHelpers:
    """Unit — the pieces around `negotiate_language` (whose own cases are in
    tests/test_checkout_stub.py, where it was written for the stub page)."""

    async def test_request_locale_reads_accept_language(self):
        def request(*headers: tuple[bytes, bytes]) -> Request:
            return Request({"type": "http", "headers": list(headers)})

        assert await request_locale(request((b"accept-language", b"en"))) == "en"
        assert (
            await request_locale(request((b"accept-language", b"en-GB,en;q=0.9,pt;q=0.8"))) == "en"
        )
        assert await request_locale(request((b"accept-language", b"pt"))) == "pt"
        assert await request_locale(request((b"accept-language", b"fr"))) == DEFAULT_LOCALE
        assert await request_locale(request()) == DEFAULT_LOCALE

    @pytest.mark.parametrize(
        ("value", "expected"),
        [("en", "en"), ("pt", "pt"), ("fr", "pt"), ("EN", "pt"), ("", "pt"), (None, "pt")],
    )
    def test_normalize_locale_never_raises(self, value, expected):
        assert normalize_locale(value) == expected

    def test_the_stub_checkout_page_has_copy_for_every_supported_language(self):
        assert set(checkout_stub._COPY) == set(SUPPORTED_LOCALES)


class TestConfirmationLanguage:
    async def test_a_pack_booking_made_in_english_is_confirmed_in_english(
        self, client, auth_headers, db_session, test_org, test_room, test_user, test_member, emails
    ):
        await _give_hours(db_session, test_org, test_user)
        await _book(client, {**auth_headers, **ENGLISH}, test_room, method="package")
        assert len(emails.sent) == 1
        message = emails.sent[0]
        assert message.subject == f"Booking confirmed — {test_room.name}"
        assert '<html lang="en">' in message.html_body
        # The booking's own space says where it is (the fixture has no
        # coordinates, so "Get directions" is a search for the address).
        assert "Address: addr, Lisbon\n" in message.text_body
        assert (
            "Get directions: https://www.google.com/maps/search/?api=1&query=addr%2C%20Lisbon\n"
        ) in message.text_body

    @pytest.mark.parametrize("headers", [PORTUGUESE, {}, {"Accept-Language": "fr-FR,fr;q=0.9"}])
    async def test_without_english_it_is_portuguese(
        self,
        client,
        auth_headers,
        db_session,
        test_org,
        test_room,
        test_user,
        test_member,
        emails,
        headers,
    ):
        await _give_hours(db_session, test_org, test_user)
        await _book(client, {**auth_headers, **headers}, test_room, method="package")
        assert emails.sent[0].subject == f"Reserva confirmada — {test_room.name}"
        assert "Morada: addr, Lisbon\n" in emails.sent[0].text_body

    async def test_the_checkout_session_carries_the_language_to_the_webhook(
        self, client, auth_headers, test_room, test_member, payments, emails
    ):
        created = await _book(client, {**auth_headers, **ENGLISH}, test_room)
        booking = created["booking"]
        # What the gateway was asked to remember for this session.
        assert payments.sessions[_session_id(booking)]["locale"] == "en"
        assert emails.sent == []

        # The provider's call has no customer behind it — and no
        # Accept-Language: the metadata is all there is.
        payload = checkout_completed_event(
            session_id=_session_id(booking),
            kind=CheckoutKind.booking,
            reference_id=booking["id"],
            org_id=test_room.org_id,
            locale="en",
        )
        resp = await client.post(
            WEBHOOK_URL,
            content=payload,
            headers={"Stripe-Signature": payments.sign_payload(payload)},
        )
        assert resp.status_code == 200, resp.text
        assert resp.json()["handled"] is True
        assert [m.subject for m in emails.sent] == [f"Booking confirmed — {test_room.name}"]
        assert "Address: addr, Lisbon\n" in emails.sent[0].text_body

    @pytest.mark.parametrize("metadata_locale", [None, "fr", ""])
    async def test_a_session_without_a_usable_language_confirms_in_portuguese(
        self, client, auth_headers, test_room, test_member, payments, emails, metadata_locale
    ):
        """A session created before U09 has no `locale` in its metadata."""
        booking = (await _book(client, auth_headers, test_room))["booking"]
        payload = checkout_completed_event(
            session_id=_session_id(booking),
            kind=CheckoutKind.booking,
            reference_id=booking["id"],
            org_id=test_room.org_id,
            locale=metadata_locale,
        )
        resp = await client.post(
            WEBHOOK_URL,
            content=payload,
            headers={"Stripe-Signature": payments.sign_payload(payload), **ENGLISH},
        )
        assert resp.status_code == 200, resp.text
        assert [m.subject for m in emails.sent] == [f"Reserva confirmada — {test_room.name}"]

    async def test_paying_on_the_stub_page_uses_the_sessions_language_not_the_browsers(
        self, client, auth_headers, test_room, test_member, payments, emails
    ):
        booking = (await _book(client, {**auth_headers, **ENGLISH}, test_room))["booking"]
        resp = await client.post(
            f"/checkout/stub/{_session_id(booking)}/pay",
            headers={"Accept-Language": "pt-PT,pt;q=0.9"},
            follow_redirects=False,
        )
        assert resp.status_code == 303, resp.text
        assert [m.subject for m in emails.sent] == [f"Booking confirmed — {test_room.name}"]

    async def test_pagar_agora_restarts_the_session_in_the_language_of_that_request(
        self, client, auth_headers, test_room, test_member, payments
    ):
        booking = (await _book(client, {**auth_headers, **PORTUGUESE}, test_room))["booking"]
        assert payments.sessions[_session_id(booking)]["locale"] == "pt"
        # Backing out on the stub page lets the hold go; "Pagar agora" retries it.
        resp = await client.post(
            f"/checkout/stub/{_session_id(booking)}/cancel", follow_redirects=False
        )
        assert resp.status_code == 303, resp.text
        resp = await client.post(
            f"{API}/bookings/{booking['id']}/checkout", headers={**auth_headers, **ENGLISH}
        )
        assert resp.status_code == 200, resp.text
        assert payments.sessions[_session_id(booking)]["locale"] == "en"

    async def test_an_operators_confirmation_is_portuguese_whatever_their_browser_says(
        self, client, admin_headers, db_session, test_org, test_room, admin_user, emails
    ):
        booking = await _booking_row(
            db_session, test_org, test_room, admin_user, BookingStatus.pending
        )
        resp = await client.put(
            f"{API}/admin/bookings/{booking.id}",
            params={"org_id": str(test_org.id)},
            json={"status": "confirmed"},
            headers={**admin_headers, **ENGLISH},
        )
        assert resp.status_code == 200, resp.text
        assert [m.subject for m in emails.sent] == [f"Reserva confirmada — {test_room.name}"]
        # The operator's confirmation carries the address too.
        assert "Morada: addr, Lisbon\n" in emails.sent[0].text_body


class TestCancellationLanguage:
    async def test_a_customer_cancelling_in_english_is_answered_in_english(
        self, client, auth_headers, db_session, test_org, test_room, test_user, test_member, emails
    ):
        booking = await _booking_row(db_session, test_org, test_room, test_user)
        resp = await client.delete(
            f"{API}/bookings/{booking.id}", headers={**auth_headers, **ENGLISH}
        )
        assert resp.status_code == 204, resp.text
        assert [m.subject for m in emails.sent] == [f"Booking cancelled — {test_room.name}"]
        assert "are now in your hour bank" in emails.sent[0].text_body

    async def test_a_customer_cancelling_in_portuguese_is_answered_in_portuguese(
        self, client, auth_headers, db_session, test_org, test_room, test_user, test_member, emails
    ):
        booking = await _booking_row(db_session, test_org, test_room, test_user)
        resp = await client.delete(f"{API}/bookings/{booking.id}", headers=auth_headers)
        assert resp.status_code == 204, resp.text
        assert [m.subject for m in emails.sent] == [f"Reserva cancelada — {test_room.name}"]

    async def test_an_operators_cancellation_is_portuguese(
        self, client, admin_headers, db_session, test_org, test_room, admin_user, emails
    ):
        booking = await _booking_row(db_session, test_org, test_room, admin_user)
        resp = await client.put(
            f"{API}/admin/bookings/{booking.id}",
            params={"org_id": str(test_org.id)},
            json={"status": "cancelled"},
            headers={**admin_headers, **ENGLISH},
        )
        assert resp.status_code == 200, resp.text
        assert [m.subject for m in emails.sent] == [f"Reserva cancelada — {test_room.name}"]


class TestStripeMetadata:
    """The live gateway puts the language where the webhook will find it."""

    @pytest.fixture
    def gateway(self) -> StripeGateway:
        return StripeGateway(
            secret_key="sk_test_not_a_real_key",
            webhook_secret="whsec_not_a_real_secret",
            currency="eur",
            success_url="http://test/success",
            cancel_url="http://test/cancel",
        )

    async def _created_params(self, gateway, monkeypatch, **kwargs) -> dict:
        captured: dict = {}

        class _Session:
            id = "cs_test_1"
            url = "https://checkout.stripe.test/cs_test_1"

        async def create_async(params):
            captured.update(params)
            return _Session()

        # No network: the SDK's create call is replaced, the gateway's own
        # parameter building is what runs.
        monkeypatch.setattr(gateway._client.v1.checkout.sessions, "create_async", create_async)
        await gateway.create_checkout_session(
            amount=Decimal("22.00"),
            description="Sala A — 2h",
            kind=CheckoutKind.booking,
            reference_id=uuid.uuid4(),
            org_id=uuid.uuid4(),
            **kwargs,
        )
        return captured

    async def test_the_locale_rides_in_the_session_metadata(self, gateway, monkeypatch):
        params = await self._created_params(gateway, monkeypatch, locale="en")
        assert params["metadata"]["locale"] == "en"
        assert set(params["metadata"]) == {"kind", "reference_id", "org_id", "locale"}

    async def test_no_locale_no_key(self, gateway, monkeypatch):
        """A pack purchase sends no email: its metadata is unchanged."""
        params = await self._created_params(gateway, monkeypatch)
        assert set(params["metadata"]) == {"kind", "reference_id", "org_id"}
