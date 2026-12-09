"""U05 — one avulso hourly price per organisation.

`organizations.payg_hourly_rate` is the price of a pay-as-you-go hour in
every room; `Room.effective_hourly_rate` is the one place that decides what
an hour costs (that price, or the room's own while the organisation has
none), and both the charge paths and every room payload read it. An admin
edits it at `/admin/pricing`, next to the packs.

Nothing that exists is repriced: a booking keeps its amount and the price
it was made at, so a cancellation credit is the hours that were paid for,
whatever an hour costs on the day of the cancellation.
"""

import importlib.util
import uuid
from datetime import UTC, datetime, time, timedelta
from decimal import Decimal
from pathlib import Path

import pytest
import pytest_asyncio
from app.auth import create_access_token
from app.models.audit import AdminAction
from app.models.booking import Booking, BookingStatus, PaymentMethod
from app.models.organization import MemberRole, Organization, OrganizationMember, OrgPlan
from app.models.package import Package, PurchaseStatus, UserPackagePurchase
from app.models.space import AvailabilityRule, Room, Space
from app.models.user import User
from app.payments import CheckoutKind
from app.routers import recurrences
from sqlalchemy import func, select, update

from tests.conftest import cached_password_hash, checkout_completed_event

API = "/api/v1"
ROOM_RATE = Decimal("11.00")  # conftest's test_room
MIGRATION = (
    Path(__file__).resolve().parents[1] / "alembic" / "versions" / "0024_payg_hourly_rate.py"
)


def _monday(days_out: int = 14, hour: int = 10) -> datetime:
    today = datetime.now(tz=UTC).date()
    days_ahead = (0 - today.weekday()) % 7 or 7
    day = today + timedelta(days=days_ahead + days_out)
    return datetime.combine(day, time(hour, 0), tzinfo=UTC)


def _org(org) -> dict:
    return {"org_id": str(org.id)}


def _headers(user: User) -> dict:
    token = create_access_token({"sub": str(user.id), "email": user.email, "name": user.name})
    return {"Authorization": f"Bearer {token}"}


async def _member(db_session, org, email: str, role: MemberRole) -> dict:
    user = User(
        email=email, name=email.split("@", maxsplit=1)[0], password_hash=cached_password_hash()
    )
    db_session.add(user)
    await db_session.flush()
    db_session.add(OrganizationMember(org_id=org.id, user_id=user.id, role=role))
    await db_session.commit()
    return _headers(user)


async def _set_price(db_session, org, rate: str | None) -> None:
    """The organisation's price as a fixture would have it — not through the
    endpoint, so a test of a charge path does not depend on the endpoint's
    write to the rooms."""
    await db_session.execute(
        update(Organization)
        .where(Organization.id == org.id)
        .values(payg_hourly_rate=None if rate is None else Decimal(rate))
    )
    await db_session.commit()


async def _put_price(client, headers, org, rate) -> None:
    resp = await client.put(
        f"{API}/admin/pricing", params=_org(org), json={"hourly_rate": rate}, headers=headers
    )
    assert resp.status_code == 200, resp.text


async def _book(client, headers, room, start: datetime, hours: int = 2, method: str = "hourly"):
    resp = await client.post(
        f"{API}/bookings",
        json={
            "room_id": str(room.id),
            "start_time": start.isoformat(),
            "end_time": (start + timedelta(hours=hours)).isoformat(),
            "payment_method": method,
        },
        headers=headers,
    )
    assert resp.status_code == 201, resp.text
    return resp.json()["booking"]


async def _pay(client, payments, booking: dict) -> None:
    payload = checkout_completed_event(
        session_id=f"cs_stub_{uuid.UUID(booking['id']).hex}",
        kind=CheckoutKind.booking,
        reference_id=booking["id"],
        org_id=booking["org_id"],
    )
    resp = await client.post(
        f"{API}/webhooks/stripe",
        content=payload,
        headers={"Stripe-Signature": payments.sign_payload(payload)},
    )
    assert resp.status_code == 200, resp.text


async def _row(db_session, model, row_id):
    return (
        await db_session.execute(
            select(model)
            .where(model.id == uuid.UUID(str(row_id)))
            .execution_options(populate_existing=True)
        )
    ).scalar_one()


async def _credit(db_session, booking_id) -> UserPackagePurchase:
    return (
        await db_session.execute(
            select(UserPackagePurchase)
            .where(UserPackagePurchase.source_booking_id == uuid.UUID(str(booking_id)))
            .execution_options(populate_existing=True)
        )
    ).scalar_one()


@pytest_asyncio.fixture
async def second_room(db_session, test_org, test_space) -> Room:
    """A second room of the same organisation, at another price and inactive:
    the organisation's price covers it too."""
    room = Room(
        space_id=test_space.id,
        org_id=test_org.id,
        name="Sala B",
        capacity=2,
        hourly_rate=Decimal("18.00"),
        is_active=False,
        images=[],
        amenities=[],
    )
    db_session.add(room)
    await db_session.commit()
    await db_session.refresh(room)
    return room


@pytest_asyncio.fixture
async def other_org(db_session) -> Organization:
    org = Organization(name="Other", slug="other-org", plan=OrgPlan.starter, settings={})
    db_session.add(org)
    await db_session.flush()
    space = Space(org_id=org.id, name="Other Space", timezone="UTC", images=[], amenities=[])
    db_session.add(space)
    await db_session.flush()
    db_session.add(
        Room(
            space_id=space.id,
            org_id=org.id,
            name="Sala X",
            hourly_rate=Decimal("30.00"),
            images=[],
            amenities=[],
        )
    )
    await db_session.commit()
    await db_session.refresh(org)
    return org


class TestThePricingEndpoint:
    async def test_an_organisation_without_a_price_reports_what_its_rooms_charge(
        self, client, admin_headers, test_org, test_room, second_room
    ):
        resp = await client.get(
            f"{API}/admin/pricing", params=_org(test_org), headers=admin_headers
        )
        assert resp.status_code == 200, resp.text
        assert resp.json() == {
            "pricing": {"hourly_rate": None, "currency": "EUR", "room_rates": ["11.00", "18.00"]}
        }

    async def test_setting_the_price_answers_wrapped_and_is_read_back(
        self, client, admin_headers, test_org, test_room
    ):
        resp = await client.put(
            f"{API}/admin/pricing",
            params=_org(test_org),
            json={"hourly_rate": "15.50"},
            headers=admin_headers,
        )
        assert resp.status_code == 200, resp.text
        assert resp.json() == {
            "pricing": {"hourly_rate": "15.50", "currency": "EUR", "room_rates": ["15.50"]}
        }
        again = await client.get(
            f"{API}/admin/pricing", params=_org(test_org), headers=admin_headers
        )
        assert again.json() == resp.json()

    async def test_every_room_of_the_organisation_takes_it_and_no_other_organisation_does(
        self, client, admin_headers, test_org, test_room, second_room, other_org, db_session
    ):
        """The rooms' own column is what the release before U05 charges: it
        must hold the new price too, in the active and the inactive room."""
        await _put_price(client, admin_headers, test_org, "15.00")

        org = await _row(db_session, Organization, test_org.id)
        assert org.payg_hourly_rate == Decimal("15.00")
        for room in (test_room, second_room):
            fresh = await _row(db_session, Room, room.id)
            assert fresh.hourly_rate == Decimal("15.00")
            assert fresh.effective_hourly_rate == Decimal("15.00")

        untouched = await _row(db_session, Organization, other_org.id)
        assert untouched.payg_hourly_rate is None
        other_rate = await db_session.scalar(
            select(Room.hourly_rate).where(Room.org_id == other_org.id)
        )
        assert other_rate == Decimal("30.00")

    async def test_the_change_is_in_the_audit_trail(
        self, client, admin_headers, admin_user, test_org, test_room, db_session
    ):
        await _put_price(client, admin_headers, test_org, "12.00")
        await _put_price(client, admin_headers, test_org, "13.50")
        # The price already in force, saved again: nothing changed, no row.
        await _put_price(client, admin_headers, test_org, "13.50")

        rows = (
            (
                await db_session.execute(
                    select(AdminAction)
                    .where(AdminAction.action == "pricing.update")
                    .order_by(AdminAction.created_at)
                )
            )
            .scalars()
            .all()
        )
        assert [(r.before["payg_hourly_rate"], r.after["payg_hourly_rate"]) for r in rows] == [
            (None, "12.00"),
            ("12.00", "13.50"),
        ]
        assert {(r.org_id, r.entity_type, r.entity_id, r.actor_user_id) for r in rows} == {
            (test_org.id, "organization", test_org.id, admin_user.id)
        }

    async def test_saving_the_price_in_force_again_realigns_a_room_that_drifted(
        self, client, admin_headers, test_org, test_room, db_session
    ):
        """A room's own column edited behind the API's back (or by the
        release before U05 during a rollback) comes back into line."""
        await _put_price(client, admin_headers, test_org, "15.00")
        await db_session.execute(
            update(Room).where(Room.id == test_room.id).values(hourly_rate=Decimal("9.00"))
        )
        await db_session.commit()

        await _put_price(client, admin_headers, test_org, "15.00")

        assert (await _row(db_session, Room, test_room.id)).hourly_rate == Decimal("15.00")

    async def test_an_admin_who_is_not_the_owner_may_set_it_like_a_pack_price(
        self, client, test_org, test_room, db_session
    ):
        admin = await _member(db_session, test_org, "gestor@test.com", MemberRole.admin)
        resp = await client.put(
            f"{API}/admin/pricing", params=_org(test_org), json={"hourly_rate": 14}, headers=admin
        )
        assert resp.status_code == 200, resp.text
        assert resp.json()["pricing"]["hourly_rate"] == "14.00"

    async def test_a_customer_can_neither_read_nor_set_it(
        self, client, auth_headers, test_member, test_org, db_session
    ):
        params = _org(test_org)
        read = await client.get(f"{API}/admin/pricing", params=params, headers=auth_headers)
        write = await client.put(
            f"{API}/admin/pricing",
            params=params,
            json={"hourly_rate": "1.00"},
            headers=auth_headers,
        )
        assert (read.status_code, write.status_code) == (403, 403)
        assert (await _row(db_session, Organization, test_org.id)).payg_hourly_rate is None

    async def test_without_a_session_it_is_401(self, client, test_org):
        params = _org(test_org)
        assert (await client.get(f"{API}/admin/pricing", params=params)).status_code == 401
        resp = await client.put(f"{API}/admin/pricing", params=params, json={"hourly_rate": "1"})
        assert resp.status_code == 401

    async def test_an_admin_of_another_organisation_is_refused(
        self, client, admin_headers, test_org, other_org, db_session
    ):
        """The admin check is per organisation (CLAUDE.md §4)."""
        params = _org(other_org)
        read = await client.get(f"{API}/admin/pricing", params=params, headers=admin_headers)
        write = await client.put(
            f"{API}/admin/pricing",
            params=params,
            json={"hourly_rate": "1.00"},
            headers=admin_headers,
        )
        assert (read.status_code, write.status_code) == (403, 403)
        assert (await _row(db_session, Organization, other_org.id)).payg_hourly_rate is None

    @pytest.mark.parametrize(
        "body",
        [
            {"hourly_rate": "0"},
            {"hourly_rate": "0.00"},
            {"hourly_rate": "-5"},
            {"hourly_rate": "12.345"},
            {"hourly_rate": 12.345},
            {"hourly_rate": "100000000.00"},
            {"hourly_rate": "doze"},
            {"hourly_rate": "NaN"},
            {"hourly_rate": "Infinity"},
            {"hourly_rate": None},
            {},
        ],
    )
    async def test_an_amount_that_is_not_a_positive_price_in_cents_is_422(
        self, client, admin_headers, test_org, test_room, db_session, body
    ):
        resp = await client.put(
            f"{API}/admin/pricing", params=_org(test_org), json=body, headers=admin_headers
        )
        assert resp.status_code == 422, resp.text
        assert (await _row(db_session, Organization, test_org.id)).payg_hourly_rate is None
        assert (await _row(db_session, Room, test_room.id)).hourly_rate == ROOM_RATE

    async def test_the_database_refuses_a_zero_price_too(self, db_session, test_org):
        """For the writers that never pass through the API."""
        from sqlalchemy.exc import IntegrityError

        with pytest.raises(IntegrityError):
            await db_session.execute(
                update(Organization)
                .where(Organization.id == test_org.id)
                .values(payg_hourly_rate=Decimal("0.00"))
            )
        await db_session.rollback()


class TestEveryPayloadShowsThePriceCharged:
    async def test_the_public_room_carries_the_organisations_price_not_its_own(
        self, client, test_org, test_space, test_room, db_session
    ):
        """Even when the room's own column disagrees (a row edited by hand,
        or by the release before U05 during a rollback): what the customer
        sees is what `POST /bookings` charges."""
        await _set_price(db_session, test_org, "15.00")
        assert (await _row(db_session, Room, test_room.id)).hourly_rate == ROOM_RATE

        resp = await client.get(f"{API}/spaces/{test_space.id}")
        assert resp.status_code == 200, resp.text
        assert [r["hourly_rate"] for r in resp.json()["rooms"]] == ["15.00"]

    async def test_without_an_organisation_price_the_room_shows_its_own(
        self, client, test_space, test_room
    ):
        resp = await client.get(f"{API}/spaces/{test_space.id}")
        assert [r["hourly_rate"] for r in resp.json()["rooms"]] == ["11.00"]

    async def test_booking_rows_and_the_admin_room_carry_it_too(
        self, client, auth_headers, admin_headers, test_member, test_org, test_room, db_session
    ):
        await _set_price(db_session, test_org, "15.00")
        await _book(client, auth_headers, test_room, _monday())

        mine = await client.get(f"{API}/bookings/me", headers=auth_headers)
        assert [b["room"]["hourly_rate"] for b in mine.json()["bookings"]] == ["15.00"]
        # The row's own price is the room's: it is not sent twice (P2.2).
        assert "hourly_rate" not in mine.json()["bookings"][0]
        room = await client.get(
            f"{API}/admin/rooms/{test_room.id}", params=_org(test_org), headers=admin_headers
        )
        assert room.json()["room"]["hourly_rate"] == "15.00"

    async def test_a_list_row_names_its_own_price_only_once_the_price_has_moved_on(
        self, client, auth_headers, admin_headers, test_member, test_org, test_room, db_session
    ):
        """What the cancel dialog needs to state the credit: the booking's
        price when it is no longer the room's, nothing extra otherwise."""
        await _set_price(db_session, test_org, "11.00")
        await _book(client, auth_headers, test_room, _monday(hour=10))
        await _set_price(db_session, test_org, "15.00")
        await _book(client, auth_headers, test_room, _monday(hour=14))

        mine = await client.get(f"{API}/bookings/me", headers=auth_headers)
        rows = sorted(mine.json()["bookings"], key=lambda b: b["start_time"])
        assert [b["room"]["hourly_rate"] for b in rows] == ["15.00", "15.00"]
        assert rows[0]["hourly_rate"] == "11.00"
        assert "hourly_rate" not in rows[1]
        listed = await client.get(
            f"{API}/admin/bookings", params=_org(test_org), headers=admin_headers
        )
        by_start = sorted(listed.json()["bookings"], key=lambda b: b["start_time"])
        assert [b.get("hourly_rate") for b in by_start] == ["11.00", None]


class TestEveryChargeReadsTheOnePrice:
    async def test_an_hourly_booking_is_charged_at_the_organisations_price(
        self, client, auth_headers, test_member, test_org, test_room, payments, db_session
    ):
        """The room's own column still says 11.00: it is not what is read."""
        await _set_price(db_session, test_org, "15.00")

        booking = await _book(client, auth_headers, test_room, _monday(), hours=2)

        assert Decimal(booking["total_amount"]) == Decimal("30.00")
        assert Decimal(booking["hourly_rate"]) == Decimal("15.00")
        row = await _row(db_session, Booking, booking["id"])
        assert (row.total_amount, row.hourly_rate) == (Decimal("30.00"), Decimal("15.00"))
        # And Checkout asks for that amount.
        (session,) = payments.sessions.values()
        assert session["amount_cents"] == 3000

    async def test_the_paid_share_of_a_mixed_booking_is_too(
        self, client, auth_headers, test_member, test_org, test_user, test_room, db_session
    ):
        await _set_price(db_session, test_org, "15.00")
        pack = Package(org_id=test_org.id, name="Pack", hours=10, price=Decimal("100.00"))
        db_session.add(pack)
        await db_session.flush()
        now = datetime.now(tz=UTC)
        db_session.add(
            UserPackagePurchase(
                user_id=test_user.id,
                package_id=pack.id,
                org_id=test_org.id,
                hours_total=Decimal(1),
                hours_used=Decimal(0),
                hours_remaining=Decimal(1),
                purchased_at=now,
                expires_at=now + timedelta(days=30),
                status=PurchaseStatus.active,
            )
        )
        await db_session.commit()

        booking = await _book(client, auth_headers, test_room, _monday(), hours=3, method="mixed")

        assert booking["payment_method"] == "mixed"
        assert Decimal(booking["package_hours_used"]) == Decimal(1)
        assert Decimal(booking["total_amount"]) == Decimal("30.00")  # two hours at 15.00

    async def test_an_operators_manual_booking_is_valued_at_it(
        self, client, admin_headers, test_org, test_user, test_member, test_room, db_session
    ):
        await _set_price(db_session, test_org, "15.00")
        start = _monday()
        resp = await client.post(
            f"{API}/admin/bookings",
            params=_org(test_org),
            json={
                "user_id": str(test_user.id),
                "room_id": str(test_room.id),
                "start_time": start.isoformat(),
                "end_time": (start + timedelta(hours=2)).isoformat(),
            },
            headers=admin_headers,
        )
        assert resp.status_code == 201, resp.text
        booking = resp.json()["booking"]
        assert Decimal(booking["total_amount"]) == Decimal("30.00")
        assert Decimal(booking["hourly_rate"]) == Decimal("15.00")

    async def test_each_occurrence_of_a_weekly_series_is_too(
        self, client, auth_headers, test_member, test_org, test_room, db_session, monkeypatch
    ):
        monkeypatch.setattr(recurrences.settings, "RECURRING_BOOKINGS_ENABLED", True)
        await _set_price(db_session, test_org, "15.00")
        start = _monday()
        resp = await client.post(
            f"{API}/recurrences",
            json={
                "room_id": str(test_room.id),
                "start_time": start.isoformat(),
                "end_time": (start + timedelta(hours=2)).isoformat(),
                "frequency": "weekly",
                "until_date": (start + timedelta(weeks=1)).date().isoformat(),
            },
            headers=auth_headers,
        )
        assert resp.status_code == 201, resp.text
        rows = (await db_session.execute(select(Booking.total_amount, Booking.hourly_rate))).all()
        assert rows == [(Decimal("30.00"), Decimal("15.00"))] * 2

    async def test_without_an_organisation_price_the_room_charges_its_own_as_before(
        self, client, auth_headers, test_member, test_room, db_session
    ):
        booking = await _book(client, auth_headers, test_room, _monday(), hours=2)
        assert Decimal(booking["total_amount"]) == Decimal("22.00")
        assert Decimal(booking["hourly_rate"]) == ROOM_RATE


class TestNothingThatExistsIsRepriced:
    async def test_a_paid_booking_keeps_its_amount_and_its_credit_is_the_hours_paid_for(
        self,
        client,
        auth_headers,
        admin_headers,
        test_member,
        test_org,
        test_room,
        payments,
        db_session,
    ):
        """Booked and paid at 11.00 (2 h = 22.00); the price goes to 15.00;
        the booking is cancelled. The credit is 2 hours — not 22.00 / 15.00
        = 1.47 — and the amount on record is still 22.00."""
        await _put_price(client, admin_headers, test_org, "11.00")
        booking = await _book(client, auth_headers, test_room, _monday(), hours=2)
        await _pay(client, payments, booking)

        await _put_price(client, admin_headers, test_org, "15.00")

        row = await _row(db_session, Booking, booking["id"])
        assert (row.total_amount, row.hourly_rate) == (Decimal("22.00"), Decimal("11.00"))
        assert row.status is BookingStatus.confirmed

        resp = await client.delete(f"{API}/bookings/{booking['id']}", headers=auth_headers)
        assert resp.status_code == 204, resp.text
        credit = await _credit(db_session, booking["id"])
        assert credit.hours_total == credit.hours_remaining == Decimal("2.00")
        assert credit.amount_paid == Decimal("22.00")

    async def test_a_cheaper_price_later_does_not_inflate_the_credit_either(
        self,
        client,
        auth_headers,
        admin_headers,
        test_member,
        test_org,
        test_room,
        payments,
        db_session,
    ):
        await _put_price(client, admin_headers, test_org, "20.00")
        booking = await _book(client, auth_headers, test_room, _monday(), hours=1)
        await _pay(client, payments, booking)
        await _put_price(client, admin_headers, test_org, "5.00")

        resp = await client.put(
            f"{API}/admin/bookings/{booking['id']}",
            params=_org(test_org),
            json={"status": "cancelled"},
            headers=admin_headers,
        )
        assert resp.status_code == 200, resp.text
        credit = await _credit(db_session, booking["id"])
        assert credit.hours_total == Decimal("1.00")  # not 20.00 / 5.00 = 4 hours

    async def test_an_unpaid_hold_is_paid_at_the_amount_it_was_made_for(
        self,
        client,
        auth_headers,
        admin_headers,
        test_member,
        test_org,
        test_room,
        payments,
        db_session,
    ):
        """The price changes between the booking and its payment: Checkout
        was opened for 22.00 and that is what confirms it."""
        await _put_price(client, admin_headers, test_org, "11.00")
        booking = await _book(client, auth_headers, test_room, _monday(), hours=2)
        await _put_price(client, admin_headers, test_org, "15.00")

        await _pay(client, payments, booking)

        row = await _row(db_session, Booking, booking["id"])
        assert row.status is BookingStatus.confirmed
        assert (row.total_amount, row.hourly_rate) == (Decimal("22.00"), Decimal("11.00"))

    async def test_a_purchased_pack_is_left_exactly_as_it_was(
        self, client, admin_headers, test_org, test_user, test_member, test_room, db_session
    ):
        pack = Package(org_id=test_org.id, name="Pack 10h", hours=10, price=Decimal("100.00"))
        db_session.add(pack)
        await db_session.flush()
        now = datetime.now(tz=UTC)
        purchase = UserPackagePurchase(
            user_id=test_user.id,
            package_id=pack.id,
            org_id=test_org.id,
            hours_total=Decimal(10),
            hours_used=Decimal(3),
            hours_remaining=Decimal(7),
            amount_paid=Decimal("100.00"),
            purchased_at=now,
            expires_at=now + timedelta(days=30),
            status=PurchaseStatus.active,
        )
        db_session.add(purchase)
        await db_session.commit()

        await _put_price(client, admin_headers, test_org, "25.00")

        after = await _row(db_session, UserPackagePurchase, purchase.id)
        assert (after.hours_total, after.hours_used, after.hours_remaining, after.amount_paid) == (
            Decimal("10.00"),
            Decimal("3.00"),
            Decimal("7.00"),
            Decimal("100.00"),
        )
        assert (await _row(db_session, Package, pack.id)).price == Decimal("100.00")

    async def test_a_booking_written_by_the_previous_release_falls_back_to_todays_price(
        self, client, admin_headers, test_org, test_user, test_member, test_room, db_session
    ):
        """No `hourly_rate` on the row: only a release older than U05 writes
        that (after a rolled-back deploy). Its credit is computed the way
        that release would — amount / the price in force."""
        start = _monday()
        booking = Booking(
            org_id=test_org.id,
            room_id=test_room.id,
            user_id=test_user.id,
            start_time=start,
            end_time=start + timedelta(hours=2),
            duration_hours=Decimal("2.00"),
            total_amount=Decimal("22.00"),
            status=BookingStatus.confirmed,
            payment_method=PaymentMethod.hourly,
        )
        db_session.add(booking)
        await db_session.commit()

        resp = await client.put(
            f"{API}/admin/bookings/{booking.id}",
            params=_org(test_org),
            json={"status": "cancelled"},
            headers=admin_headers,
        )
        assert resp.status_code == 200, resp.text
        assert (await _credit(db_session, booking.id)).hours_total == Decimal("2.00")


class TestRoomsUnderOnePrice:
    async def _create(self, client, headers, org, space, **body):
        return await client.post(
            f"{API}/admin/spaces/{space.id}/rooms",
            params=_org(org),
            json={"name": "Sala Nova", **body},
            headers=headers,
        )

    async def test_a_new_room_takes_the_organisations_price(
        self, client, admin_headers, test_org, test_space, db_session
    ):
        await _set_price(db_session, test_org, "15.00")
        resp = await self._create(client, admin_headers, test_org, test_space)
        assert resp.status_code == 201, resp.text
        assert resp.json()["room"]["hourly_rate"] == "15.00"
        row = await _row(db_session, Room, resp.json()["room"]["id"])
        assert row.hourly_rate == Decimal("15.00")

    async def test_naming_the_same_price_is_accepted_and_another_is_409(
        self, client, admin_headers, test_org, test_space, db_session
    ):
        await _set_price(db_session, test_org, "15.00")
        same = await self._create(client, admin_headers, test_org, test_space, hourly_rate="15.00")
        other = await self._create(client, admin_headers, test_org, test_space, hourly_rate="12.00")
        assert (same.status_code, other.status_code) == (201, 409)
        assert "whole organisation" in other.json()["detail"]
        assert await db_session.scalar(select(func.count()).select_from(Room)) == 1

    async def test_without_an_organisation_price_the_room_still_names_its_own(
        self, client, admin_headers, test_org, test_space
    ):
        missing = await self._create(client, admin_headers, test_org, test_space)
        given = await self._create(client, admin_headers, test_org, test_space, hourly_rate="9.50")
        assert (missing.status_code, given.status_code) == (422, 201)
        assert given.json()["room"]["hourly_rate"] == "9.50"

    async def test_a_room_cannot_be_given_a_price_of_its_own_once_there_is_one_for_all(
        self, client, admin_headers, test_org, test_room, db_session
    ):
        await _put_price(client, admin_headers, test_org, "15.00")
        url = f"{API}/admin/rooms/{test_room.id}"

        refused = await client.put(
            url, params=_org(test_org), json={"hourly_rate": "12.00"}, headers=admin_headers
        )
        assert refused.status_code == 409, refused.text
        # The same value, and every other field, go through.
        kept = await client.put(
            url,
            params=_org(test_org),
            json={"hourly_rate": "15.00", "capacity": 3},
            headers=admin_headers,
        )
        assert kept.status_code == 200, kept.text
        assert (kept.json()["room"]["hourly_rate"], kept.json()["room"]["capacity"]) == ("15.00", 3)

    async def test_without_an_organisation_price_a_room_is_repriced_as_before(
        self, client, admin_headers, test_org, test_room
    ):
        resp = await client.put(
            f"{API}/admin/rooms/{test_room.id}",
            params=_org(test_org),
            json={"hourly_rate": "12.00"},
            headers=admin_headers,
        )
        assert resp.status_code == 200, resp.text
        assert resp.json()["room"]["hourly_rate"] == "12.00"

    async def test_a_duplicate_carries_the_price_in_force(
        self, client, admin_headers, test_org, test_room, db_session
    ):
        await _set_price(db_session, test_org, "15.00")  # the room's own column still 11.00
        resp = await client.post(
            f"{API}/admin/rooms/{test_room.id}/duplicate",
            params=_org(test_org),
            headers=admin_headers,
        )
        assert resp.status_code == 201, resp.text
        copy = await _row(db_session, Room, resp.json()["room"]["id"])
        assert copy.hourly_rate == Decimal("15.00")


class TestTheDemoSeed:
    async def test_the_demo_organisation_has_one_price_and_its_rooms_carry_it(self, db_session):
        from app.seed import DEMO_HOURLY_RATE, seed_demo_data

        await seed_demo_data(db_session)
        await db_session.commit()
        org = (
            await db_session.execute(select(Organization).where(Organization.slug == "demo-space"))
        ).scalar_one()
        assert org.payg_hourly_rate == DEMO_HOURLY_RATE
        rates = (
            (await db_session.execute(select(Room.hourly_rate).where(Room.org_id == org.id)))
            .scalars()
            .all()
        )
        assert set(rates) == {DEMO_HOURLY_RATE}


class TestMigration0024:
    """The seed: nothing may change on deploy."""

    def _module(self):
        spec = importlib.util.spec_from_file_location("migration_0024", MIGRATION)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    async def _org_with_rooms(self, db_session, slug: str, *rates: str) -> Organization:
        org = Organization(name=slug, slug=slug, plan=OrgPlan.starter, settings={})
        db_session.add(org)
        await db_session.flush()
        space = Space(org_id=org.id, name=slug, timezone="UTC", images=[], amenities=[])
        db_session.add(space)
        await db_session.flush()
        for index, rate in enumerate(rates):
            room = Room(
                space_id=space.id,
                org_id=org.id,
                name=f"{slug}-{index}",
                hourly_rate=Decimal(rate),
                # An inactive room is still a room with a price.
                is_active=index != 1,
                images=[],
                amenities=[],
            )
            db_session.add(room)
            await db_session.flush()
            db_session.add(
                AvailabilityRule(
                    room_id=room.id, day_of_week=0, open_time=time(8), close_time=time(20)
                )
            )
        await db_session.commit()
        return org

    async def _seed(self, db_session) -> dict:
        connection = await db_session.connection()
        outcome = await connection.run_sync(self._module().seed_prices)
        await db_session.commit()
        return outcome

    async def test_rooms_that_agree_give_the_organisation_their_price(self, db_session):
        org = await self._org_with_rooms(db_session, "uma", "11.00", "11.00", "11.00")

        outcome = await self._seed(db_session)

        assert outcome["seeded"] == {"uma": Decimal("11.00")}
        assert outcome["per_room"] == {}
        assert (await _row(db_session, Organization, org.id)).payg_hourly_rate == Decimal("11.00")

    async def test_rooms_that_disagree_keep_their_own_prices_and_are_named(
        self, client, db_session
    ):
        """12 / 15 / 18: no single price reproduces what is charged today, so
        none is seeded and every room goes on charging its own."""
        org = await self._org_with_rooms(db_session, "tres", "12.00", "15.00", "18.00")

        outcome = await self._seed(db_session)

        assert outcome["seeded"] == {}
        assert outcome["per_room"] == {
            "tres": [Decimal("12.00"), Decimal("15.00"), Decimal("18.00")]
        }
        assert (await _row(db_session, Organization, org.id)).payg_hourly_rate is None
        rooms = (
            (
                await db_session.execute(
                    select(Room)
                    .where(Room.org_id == org.id)
                    .order_by(Room.name)
                    .execution_options(populate_existing=True)
                )
            )
            .scalars()
            .all()
        )
        assert [r.effective_hourly_rate for r in rooms] == [
            Decimal("12.00"),
            Decimal("15.00"),
            Decimal("18.00"),
        ]

    async def test_each_organisation_is_judged_on_its_own_rooms(self, db_session):
        await self._org_with_rooms(db_session, "a-igual", "20.00", "20.00")
        await self._org_with_rooms(db_session, "b-diferente", "20.00", "25.00")
        empty = Organization(name="vazia", slug="c-vazia", plan=OrgPlan.starter, settings={})
        db_session.add(empty)
        await db_session.commit()

        outcome = await self._seed(db_session)

        assert outcome["seeded"] == {"a-igual": Decimal("20.00")}
        # An organisation with no room has nothing to seed and nothing to say.
        assert outcome["per_room"] == {"b-diferente": [Decimal("20.00"), Decimal("25.00")]}

    async def test_a_shared_price_of_zero_is_not_a_price(self, db_session):
        org = await self._org_with_rooms(db_session, "gratis", "0.00", "0.00")

        outcome = await self._seed(db_session)

        assert outcome["seeded"] == {}
        assert outcome["per_room"] == {"gratis": [Decimal("0.00")]}
        assert (await _row(db_session, Organization, org.id)).payg_hourly_rate is None

    async def test_a_price_already_set_is_not_overwritten(self, db_session):
        org = await self._org_with_rooms(db_session, "definido", "11.00", "11.00")
        await _set_price(db_session, org, "14.00")

        outcome = await self._seed(db_session)

        assert outcome["seeded"] == {}
        assert (await _row(db_session, Organization, org.id)).payg_hourly_rate == Decimal("14.00")

    async def test_existing_bookings_take_their_rooms_price_of_today(
        self, db_session, test_org, test_user, test_room, second_room
    ):
        """What a cancellation would compute their credit with if it happened
        now — frozen, so that it is also what it computes with later."""
        start = _monday()

        def booking(room, hours, rate=None):
            return Booking(
                org_id=test_org.id,
                room_id=room.id,
                user_id=test_user.id,
                start_time=start,
                end_time=start + timedelta(hours=hours),
                duration_hours=Decimal(hours),
                total_amount=Decimal("1.00"),
                hourly_rate=rate,
                status=BookingStatus.cancelled,
                payment_method=PaymentMethod.hourly,
            )

        rows = [
            booking(test_room, 1),
            booking(second_room, 2),
            booking(test_room, 3, Decimal("9.99")),
        ]
        db_session.add_all(rows)
        await db_session.commit()

        outcome = await self._seed(db_session)

        assert outcome["bookings"] == 2
        rates = [(await _row(db_session, Booking, row.id)).hourly_rate for row in rows]
        assert rates == [Decimal("11.00"), Decimal("18.00"), Decimal("9.99")]
