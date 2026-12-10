"""S01: authorization and tenant-isolation regression matrix.

Tenant isolation is enforced by hand in every handler (CLAUDE.md §4; RLS is
deferred as D01), so nothing else fails when a route forgets its check. This
file does. Every API route must be classified below, the classification must
match the route's authentication dependency, and six personas exercise every
operator and customer route against the wrong organization or the wrong
customer, reading the rows back to prove nothing moved.
"""

import re
import time as clock_time
import uuid
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from types import SimpleNamespace

import pytest
import pytest_asyncio
from app.auth import create_access_token, hash_password
from app.config import settings
from app.main import app
from app.models.booking import Booking, BookingStatus, PaymentMethod
from app.models.organization import MemberRole, Organization, OrganizationMember, OrgPlan
from app.models.package import Package, PurchaseStatus, UserPackagePurchase
from app.models.recurrence import RecurrenceFrequency, RecurrenceRule
from app.models.space import AvailabilityRule, Room, Space
from app.models.user import User
from app.payments import CheckoutKind, StubPaymentGateway
from app.routers import recurrences
from app.routing_inventory import iter_api_routes
from fastapi.routing import RouteContext
from sqlalchemy import func, select

from tests.conftest import checkout_completed_event

PUBLIC = "public"  # no authentication by design
CUSTOMER = "customer"  # get_current_user; ownership or membership decides inside
OPERATOR = "operator"  # require_admin: operator membership in the org_id given
WEBHOOK = "webhook"  # the provider signature is the credential
STUB = "stub"  # local stub checkout page; 404s outside stub mode
KINDS = frozenset({PUBLIC, CUSTOMER, OPERATOR, WEBHOOK, STUB})

API = "/api/v1"
ROUTES: dict[tuple[str, str], str] = {
    ("POST", f"{API}/auth/register"): PUBLIC,
    ("POST", f"{API}/auth/register/operator"): PUBLIC,
    ("POST", f"{API}/auth/login"): PUBLIC,
    # G03: the reset flow never says whether an email exists; test_password_reset.py.
    ("POST", f"{API}/auth/password-reset/request"): PUBLIC,
    ("POST", f"{API}/auth/password-reset/confirm"): PUBLIC,
    ("POST", f"{API}/auth/enroll"): CUSTOMER,
    ("GET", f"{API}/auth/me"): CUSTOMER,
    ("GET", f"{API}/auth/memberships"): CUSTOMER,
    ("GET", f"{API}/spaces"): PUBLIC,
    ("GET", f"{API}/spaces/{{space_id}}"): PUBLIC,
    ("GET", f"{API}/rooms/{{room_id}}/availability"): PUBLIC,
    ("GET", f"{API}/bookings/me"): CUSTOMER,
    # Smart-lock access (L01).
    ("GET", f"{API}/access/me"): CUSTOMER,
    ("POST", f"{API}/access/me/rotate"): CUSTOMER,
    ("GET", f"{API}/access/me/history"): CUSTOMER,
    ("POST", f"{API}/bookings"): CUSTOMER,
    ("DELETE", f"{API}/bookings/{{booking_id}}"): CUSTOMER,
    ("POST", f"{API}/bookings/{{booking_id}}/checkout"): CUSTOMER,
    ("POST", f"{API}/recurrences"): CUSTOMER,
    ("PUT", f"{API}/recurrences/{{recurrence_id}}"): CUSTOMER,
    ("DELETE", f"{API}/recurrences/{{recurrence_id}}"): CUSTOMER,
    ("GET", f"{API}/packages"): PUBLIC,
    ("POST", f"{API}/packages/{{package_id}}/purchase"): CUSTOMER,
    ("GET", f"{API}/packages/me"): CUSTOMER,
    ("POST", f"{API}/packages/purchases/{{purchase_id}}/cancel"): CUSTOMER,
    ("GET", f"{API}/admin/dashboard"): OPERATOR,
    ("GET", f"{API}/admin/spaces"): OPERATOR,
    ("POST", f"{API}/admin/spaces"): OPERATOR,
    ("PUT", f"{API}/admin/spaces/{{space_id}}"): OPERATOR,
    ("DELETE", f"{API}/admin/spaces/{{space_id}}"): OPERATOR,
    ("POST", f"{API}/admin/spaces/{{space_id}}/rooms"): OPERATOR,
    ("PUT", f"{API}/admin/rooms/{{room_id}}"): OPERATOR,
    # G04 detail reads, duplicate, copy-to-all-days, purchases, organisation;
    # happy paths and cross-org cases in test_admin_crud.py.
    ("GET", f"{API}/admin/spaces/{{space_id}}"): OPERATOR,
    ("GET", f"{API}/admin/rooms/{{room_id}}"): OPERATOR,
    ("POST", f"{API}/admin/rooms/{{room_id}}/duplicate"): OPERATOR,
    ("POST", f"{API}/admin/rooms/{{room_id}}/availability/copy-to-all-days"): OPERATOR,
    ("GET", f"{API}/admin/bookings/{{booking_id}}"): OPERATOR,
    ("POST", f"{API}/admin/users"): OPERATOR,
    ("PUT", f"{API}/admin/users/{{user_id}}"): OPERATOR,
    ("GET", f"{API}/admin/packages/{{package_id}}"): OPERATOR,
    ("GET", f"{API}/admin/purchases"): OPERATOR,
    ("GET", f"{API}/admin/purchases/{{purchase_id}}"): OPERATOR,
    ("POST", f"{API}/admin/purchases/{{purchase_id}}/adjust"): OPERATOR,
    ("GET", f"{API}/admin/support/requests/{{request_id}}"): OPERATOR,
    ("GET", f"{API}/admin/organization"): OPERATOR,
    ("PUT", f"{API}/admin/organization"): OPERATOR,
    # U05: the avulso hourly price; its cross-org cases are in test_pricing.py too.
    ("GET", f"{API}/admin/pricing"): OPERATOR,
    ("PUT", f"{API}/admin/pricing"): OPERATOR,
    # B61: the email gateway's state and a self-addressed test send.
    ("GET", f"{API}/admin/email/status"): OPERATOR,
    ("POST", f"{API}/admin/email/test"): OPERATOR,
    # I04: the caller's own billing details (NIF, name, address).
    ("GET", f"{API}/auth/me/billing"): CUSTOMER,
    ("PUT", f"{API}/auth/me/billing"): CUSTOMER,
    # I02: the billing statement, read by `paid_at` over Lisbon days.
    ("GET", f"{API}/admin/billing/summary"): OPERATOR,
    ("GET", f"{API}/admin/billing/statement"): OPERATOR,
    ("GET", f"{API}/admin/billing/statement.csv"): OPERATOR,
    # I05: invoice records (metadata + private PDF).
    ("POST", f"{API}/admin/billing/invoices"): OPERATOR,
    ("GET", f"{API}/admin/billing/invoices"): OPERATOR,
    ("GET", f"{API}/admin/billing/invoices/{{invoice_id}}"): OPERATOR,
    ("PUT", f"{API}/admin/billing/invoices/{{invoice_id}}"): OPERATOR,
    ("DELETE", f"{API}/admin/billing/invoices/{{invoice_id}}"): OPERATOR,
    ("GET", f"{API}/admin/billing/invoices/{{invoice_id}}/pdf"): OPERATOR,
    ("GET", f"{API}/invoices/me"): CUSTOMER,
    ("GET", f"{API}/invoices/{{invoice_id}}/pdf"): CUSTOMER,
    # G02 deletion policy; guards and cross-org cases in test_deletion_policy.py.
    ("DELETE", f"{API}/admin/rooms/{{room_id}}"): OPERATOR,
    ("DELETE", f"{API}/admin/rooms/{{room_id}}/availability/{{rule_id}}"): OPERATOR,
    ("DELETE", f"{API}/admin/bookings/{{booking_id}}"): OPERATOR,
    ("POST", f"{API}/admin/users/{{user_id}}/anonymise"): OPERATOR,
    # Smart-lock access (L01).
    ("GET", f"{API}/admin/users/{{user_id}}/access"): OPERATOR,
    ("POST", f"{API}/admin/users/{{user_id}}/access/rotate"): OPERATOR,
    ("POST", f"{API}/admin/users/{{user_id}}/access/revoke"): OPERATOR,
    ("POST", f"{API}/admin/users/{{user_id}}/access/reactivate"): OPERATOR,
    ("POST", f"{API}/admin/spaces/{{space_id}}/open-door"): OPERATOR,
    ("GET", f"{API}/admin/access/report"): OPERATOR,
    ("GET", f"{API}/admin/bookings/{{booking_id}}/access"): OPERATOR,
    ("DELETE", f"{API}/admin/users/{{user_id}}"): OPERATOR,
    ("DELETE", f"{API}/admin/users/{{user_id}}/membership"): OPERATOR,
    ("DELETE", f"{API}/admin/packages/{{package_id}}"): OPERATOR,
    ("PUT", f"{API}/admin/purchases/{{purchase_id}}"): OPERATOR,
    ("DELETE", f"{API}/admin/purchases/{{purchase_id}}"): OPERATOR,
    ("DELETE", f"{API}/admin/support/requests/{{request_id}}"): OPERATOR,
    ("GET", f"{API}/admin/rooms/{{room_id}}/availability"): OPERATOR,
    ("POST", f"{API}/admin/rooms/{{room_id}}/availability"): OPERATOR,
    # C14 photos. The uploads are multipart, which the JSON sweeps below cannot
    # send: their cross-org and role cases live in tests/test_media.py.
    ("POST", f"{API}/admin/rooms/{{room_id}}/images"): OPERATOR,
    ("PUT", f"{API}/admin/rooms/{{room_id}}/images/order"): OPERATOR,
    ("DELETE", f"{API}/admin/rooms/{{room_id}}/images/{{image_id}}"): OPERATOR,
    ("POST", f"{API}/admin/spaces/{{space_id}}/images"): OPERATOR,
    ("PUT", f"{API}/admin/spaces/{{space_id}}/images/order"): OPERATOR,
    ("DELETE", f"{API}/admin/spaces/{{space_id}}/images/{{image_id}}"): OPERATOR,
    ("GET", f"{API}/admin/bookings"): OPERATOR,
    # P1.4: the operator calendar's one read; cross-org cases in test_admin_calendar.py.
    ("GET", f"{API}/admin/calendar"): OPERATOR,
    # A02 blocked time; cross-org cases in test_room_blocks.py.
    ("GET", f"{API}/admin/rooms/{{room_id}}/blocks"): OPERATOR,
    ("POST", f"{API}/admin/rooms/{{room_id}}/blocks"): OPERATOR,
    ("PUT", f"{API}/admin/rooms/{{room_id}}/blocks/{{block_id}}"): OPERATOR,
    ("DELETE", f"{API}/admin/rooms/{{room_id}}/blocks/{{block_id}}"): OPERATOR,
    ("PUT", f"{API}/admin/bookings/{{booking_id}}"): OPERATOR,
    # A01: operator booking management; cross-org cases in
    # test_admin_booking_management.py.
    ("POST", f"{API}/admin/bookings"): OPERATOR,
    ("POST", f"{API}/admin/bookings/{{booking_id}}/mark-paid"): OPERATOR,
    ("GET", f"{API}/admin/users"): OPERATOR,
    # A05; per-org role and complimentary-hours cases in test_admin_users.py.
    ("GET", f"{API}/admin/users/{{user_id}}"): OPERATOR,
    ("PUT", f"{API}/admin/users/{{user_id}}/role"): OPERATOR,
    ("POST", f"{API}/admin/users/{{user_id}}/complimentary-hours"): OPERATOR,
    ("POST", f"{API}/admin/users/{{user_id}}/password-reset"): OPERATOR,
    ("POST", f"{API}/admin/users/{{user_id}}/set-password"): OPERATOR,
    ("PUT", f"{API}/admin/purchases/{{purchase_id}}/expiry"): OPERATOR,
    ("GET", f"{API}/admin/packages"): OPERATOR,
    # C19 inbox; its cross-org cases are in test_support.py.
    ("GET", f"{API}/admin/support/requests"): OPERATOR,
    ("PUT", f"{API}/admin/support/requests/{{request_id}}"): OPERATOR,
    ("POST", f"{API}/admin/packages"): OPERATOR,
    ("PUT", f"{API}/admin/packages/{{package_id}}"): OPERATOR,
    # G01 audit trail; its cross-org cases are in test_audit.py.
    ("GET", f"{API}/admin/audit"): OPERATOR,
    ("GET", f"{API}/admin/spaces/{{space_id}}/history"): OPERATOR,
    ("GET", f"{API}/admin/rooms/{{room_id}}/history"): OPERATOR,
    ("GET", f"{API}/admin/bookings/{{booking_id}}/history"): OPERATOR,
    ("GET", f"{API}/admin/users/{{user_id}}/history"): OPERATOR,
    ("GET", f"{API}/admin/packages/{{package_id}}/history"): OPERATOR,
    ("GET", f"{API}/admin/purchases/{{purchase_id}}/history"): OPERATOR,
    ("GET", f"{API}/admin/support/requests/{{request_id}}/history"): OPERATOR,
    # C17 help form: open to visitors by design (whoever cannot sign in needs it
    # most). A signed-in sender is identified from their token; someone else's
    # booking, a bad token, throttling and the honeypot are in test_support.py.
    ("POST", f"{API}/support/requests"): PUBLIC,
    ("POST", f"{API}/support/visit-requests"): PUBLIC,
    ("POST", f"{API}/webhooks/stripe"): WEBHOOK,
    ("GET", "/checkout/stub/{session_id}"): STUB,
    ("POST", "/checkout/stub/{session_id}/pay"): STUB,
    ("POST", "/checkout/stub/{session_id}/cancel"): STUB,
    ("GET", "/health"): PUBLIC,
    # S1.5: the read-only OpenAPI card for agents — public by design.
    ("GET", "/openapi-public.json"): PUBLIC,
    # G03: the stub mailbox for browser tests; mounted only outside production
    # (test_password_reset.py proves the production app has no such route).
    ("GET", "/__test__/emails"): PUBLIC,
}

# Minimal valid bodies, so a sweep's 401/403/404 is the authorization answer and
# a positive control is not a 422 in disguise.
BODIES: dict[tuple[str, str], dict] = {
    ("PUT", f"{API}/auth/me/billing"): {"tax_id": "123456789"},
    ("POST", f"{API}/admin/spaces"): {"name": "Sweep space"},
    ("PUT", f"{API}/admin/spaces/{{space_id}}"): {"name": "Renamed"},
    ("POST", f"{API}/admin/spaces/{{space_id}}/rooms"): {"name": "Sala", "hourly_rate": "10.00"},
    ("PUT", f"{API}/admin/rooms/{{room_id}}"): {"hourly_rate": "0.01"},
    ("POST", f"{API}/admin/rooms/{{room_id}}/availability"): {"rules": []},
    ("PUT", f"{API}/admin/rooms/{{room_id}}/images/order"): {"order": []},
    ("PUT", f"{API}/admin/spaces/{{space_id}}/images/order"): {"order": []},
    ("PUT", f"{API}/admin/bookings/{{booking_id}}"): {"status": "cancelled"},
    ("POST", f"{API}/admin/bookings"): {
        "user_id": str(uuid.UUID(int=1)),
        "room_id": str(uuid.UUID(int=2)),
        "start_time": "2030-01-07T10:00:00Z",
        "end_time": "2030-01-07T11:00:00Z",
    },
    ("POST", f"{API}/admin/bookings/{{booking_id}}/mark-paid"): {"reason": "sweep"},
    ("POST", f"{API}/admin/rooms/{{room_id}}/blocks"): {
        "start_time": "2030-01-07T10:00:00Z",
        "end_time": "2030-01-07T11:00:00Z",
        "reason": "sweep",
    },
    ("PUT", f"{API}/admin/rooms/{{room_id}}/blocks/{{block_id}}"): {"reason": "sweep"},
    ("PUT", f"{API}/admin/users/{{user_id}}/role"): {"role": "admin"},
    ("PUT", f"{API}/admin/purchases/{{purchase_id}}/expiry"): {
        "expires_at": "2099-01-01T00:00:00Z",
        "reason": "sweep",
    },
    ("POST", f"{API}/admin/users/{{user_id}}/anonymise"): {"confirm": "sweep"},
    ("POST", f"{API}/admin/rooms/{{room_id}}/availability/copy-to-all-days"): {"day_of_week": 0},
    ("POST", f"{API}/admin/users"): {"email": "sweep-new@test.com", "password": "sweep-pass-123"},
    ("PUT", f"{API}/admin/users/{{user_id}}"): {"name": "Sweep"},
    ("POST", f"{API}/admin/purchases/{{purchase_id}}/adjust"): {"hours": "1", "reason": "sweep"},
    ("PUT", f"{API}/admin/organization"): {"name": "Sweep org"},
    ("PUT", f"{API}/admin/pricing"): {"hourly_rate": "1.00"},
    ("PUT", f"{API}/admin/purchases/{{purchase_id}}"): {"admin_note": "sweep"},
    ("POST", f"{API}/admin/users/{{user_id}}/complimentary-hours"): {
        "hours": "1",
        "package_id": str(uuid.UUID(int=3)),
        "reason": "sweep",
    },
    ("POST", f"{API}/admin/users/{{user_id}}/set-password"): {"password": "sweep-pass-123"},
    ("POST", f"{API}/admin/packages"): {"name": "Sweep pack", "hours": 1, "price": "1.00"},
    ("PUT", f"{API}/admin/packages/{{package_id}}"): {"price": "0.01"},
    ("PUT", f"{API}/admin/support/requests/{{request_id}}"): {"status": "closed"},
}

_PASSWORD_HASH: str | None = None


def _password_hash() -> str:
    """Argon2id is deliberately slow; every persona can share one hash."""
    global _PASSWORD_HASH  # noqa: PLW0603
    if _PASSWORD_HASH is None:
        _PASSWORD_HASH = hash_password("Senha-2026x")
    return _PASSWORD_HASH


# The anonymous sweep says nothing about WHOSE rows a customer route touches.
# Each one names the TestCustomerIsolation case that does, so a new CUSTOMER
# entry cannot ship with only the sweep behind it.
CUSTOMER_ISOLATION: dict[tuple[str, str], str] = {
    ("POST", f"{API}/auth/enroll"): "test_enrolling_joins_only_the_configured_org_as_a_member",
    ("GET", f"{API}/auth/me"): "test_my_lists_contain_only_my_rows",
    ("GET", f"{API}/auth/me/billing"): "test_billing_details_are_only_my_own",
    ("PUT", f"{API}/auth/me/billing"): "test_billing_details_are_only_my_own",
    ("GET", f"{API}/invoices/me"): "test_invoices_are_only_my_own",
    ("GET", f"{API}/invoices/{{invoice_id}}/pdf"): "test_invoices_are_only_my_own",
    ("GET", f"{API}/auth/memberships"): "test_my_lists_contain_only_my_rows",
    ("GET", f"{API}/bookings/me"): "test_my_lists_contain_only_my_rows",
    ("GET", f"{API}/access/me"): "test_access_is_only_my_own",
    ("POST", f"{API}/access/me/rotate"): "test_access_is_only_my_own",
    ("GET", f"{API}/access/me/history"): "test_access_history_is_only_mine",
    ("POST", f"{API}/bookings"): (
        "test_a_customer_cannot_book_a_room_of_an_org_they_do_not_belong_to"
    ),
    ("DELETE", f"{API}/bookings/{{booking_id}}"): (
        "test_nobody_else_can_cancel_or_pay_a_customers_booking"
    ),
    ("POST", f"{API}/bookings/{{booking_id}}/checkout"): (
        "test_nobody_else_can_cancel_or_pay_a_customers_booking"
    ),
    ("POST", f"{API}/recurrences"): (
        "test_a_customer_cannot_start_a_series_in_an_org_they_do_not_belong_to"
    ),
    ("PUT", f"{API}/recurrences/{{recurrence_id}}"): (
        "test_another_customers_series_cannot_be_edited_or_cancelled"
    ),
    ("DELETE", f"{API}/recurrences/{{recurrence_id}}"): (
        "test_another_customers_series_cannot_be_edited_or_cancelled"
    ),
    ("POST", f"{API}/packages/{{package_id}}/purchase"): (
        "test_a_purchase_is_bound_to_the_packages_org_and_to_membership"
    ),
    ("GET", f"{API}/packages/me"): "test_my_lists_contain_only_my_rows",
    ("POST", f"{API}/packages/purchases/{{purchase_id}}/cancel"): (
        "test_nobody_else_can_cancel_a_customers_purchase"
    ),
}


def _routes(kind: str) -> list[tuple[str, str]]:
    return sorted(key for key, value in ROUTES.items() if value == kind)


def _as(user: User, role_claim: str = "member") -> dict[str, str]:
    token = create_access_token(
        {"sub": str(user.id), "email": user.email, "name": user.name, "role": role_claim}
    )
    return {"Authorization": f"Bearer {token}"}


def _slot(hour: int = 10) -> tuple[datetime, datetime]:
    """An hour on a Monday one to two weeks out: inside opening hours, far from 24h rules."""
    today = datetime.now(tz=UTC).date()
    days_ahead = (0 - today.weekday()) % 7 or 7
    start = datetime.combine(today + timedelta(days=days_ahead + 7), time(hour, 0), tzinfo=UTC)
    return start, start + timedelta(hours=1)


def _url(path: str, ids: dict[str, uuid.UUID] | None = None) -> str:
    """Fill every `{param}` with the given id, or a random UUID when none is given."""
    ids = ids or {}
    return re.sub(r"\{(\w+)\}", lambda m: str(ids.get(m.group(1), uuid.uuid4())), path)


async def _send(client, method: str, path: str, *, headers=None, org_id=None, ids=None):
    kwargs: dict = {"headers": headers or {}}
    if org_id is not None:
        kwargs["params"] = {"org_id": str(org_id)}
    if method in ("POST", "PUT"):
        kwargs["json"] = BODIES.get((method, path), {})
    return await client.request(method, _url(path, ids), **kwargs)


async def _fresh(db_session, model, row_id):
    result = await db_session.execute(
        select(model).where(model.id == row_id).execution_options(populate_existing=True)
    )
    return result.scalar_one()


async def _count(db_session, model, *where) -> int:
    result = await db_session.execute(select(func.count()).select_from(model).where(*where))
    return result.scalar_one()


@pytest_asyncio.fixture
async def world(db_session) -> SimpleNamespace:
    """Two organizations with the same shape, and six personas across them."""
    w = SimpleNamespace()

    async def make_user(email: str) -> User:
        user = User(
            email=email, name=email.split("@", maxsplit=1)[0], password_hash=_password_hash()
        )
        db_session.add(user)
        await db_session.flush()
        return user

    async def join(user: User, org: Organization, role: MemberRole) -> None:
        db_session.add(OrganizationMember(org_id=org.id, user_id=user.id, role=role))

    w.cust_a = await make_user("cust-a@test.com")
    w.cust_a2 = await make_user("cust-a2@test.com")
    w.cust_b = await make_user("cust-b@test.com")
    w.op_a = await make_user("op-a@test.com")
    w.op_b = await make_user("op-b@test.com")
    w.dual = await make_user("dual@test.com")  # operates A, is only a customer of B

    start, end = _slot(10)
    for key, customer in (("a", w.cust_a), ("b", w.cust_b)):
        org = Organization(name=f"Org {key}", slug=f"org-{key}", plan=OrgPlan.starter, settings={})
        db_session.add(org)
        await db_session.flush()
        space = Space(
            org_id=org.id,
            name=f"Space {key}",
            description="d",
            address="addr",
            city="Lisboa",
            images=[],
            amenities=[],
        )
        db_session.add(space)
        await db_session.flush()
        room = Room(
            space_id=space.id,
            org_id=org.id,
            name=f"Sala {key}",
            description="d",
            capacity=4,
            hourly_rate=Decimal("11.00"),
            color="#A8D5BA",
            images=[],
            amenities=[],
        )
        db_session.add(room)
        await db_session.flush()
        for day in range(6):
            db_session.add(
                AvailabilityRule(
                    room_id=room.id, day_of_week=day, open_time=time(8, 0), close_time=time(20, 0)
                )
            )
        package = Package(
            org_id=org.id, name=f"Pack {key}", hours=10, price=Decimal("100.00"), validity_days=365
        )
        db_session.add(package)
        await db_session.flush()
        booking = Booking(
            org_id=org.id,
            room_id=room.id,
            user_id=customer.id,
            start_time=start,
            end_time=end,
            duration_hours=Decimal("1.00"),
            total_amount=Decimal("11.00"),
            status=BookingStatus.confirmed,
            payment_method=PaymentMethod.hourly,
        )
        purchase = UserPackagePurchase(
            user_id=customer.id,
            package_id=package.id,
            org_id=org.id,
            hours_total=Decimal("10.00"),
            hours_used=Decimal("0.00"),
            hours_remaining=Decimal("10.00"),
            status=PurchaseStatus.active,
            purchased_at=datetime.now(tz=UTC),
            expires_at=datetime.now(tz=UTC) + timedelta(days=365),
        )
        db_session.add_all([booking, purchase])
        await db_session.flush()
        setattr(w, f"org_{key}", org)
        setattr(w, f"space_{key}", space)
        setattr(w, f"room_{key}", room)
        setattr(w, f"package_{key}", package)
        setattr(w, f"booking_{key}", booking)
        setattr(w, f"purchase_{key}", purchase)

    await join(w.cust_a, w.org_a, MemberRole.member)
    await join(w.cust_a2, w.org_a, MemberRole.member)
    await join(w.cust_b, w.org_b, MemberRole.member)
    await join(w.op_a, w.org_a, MemberRole.owner)
    await join(w.op_b, w.org_b, MemberRole.admin)
    await join(w.dual, w.org_a, MemberRole.admin)
    await join(w.dual, w.org_b, MemberRole.member)
    await db_session.commit()
    return w


class TestClassification:
    def _api_routes(self) -> dict[tuple[str, str], RouteContext]:
        found: dict[tuple[str, str], RouteContext] = {}
        for route in iter_api_routes(app.routes):
            for method in (route.methods or set()) - {"HEAD", "OPTIONS"}:
                found[(method, route.path or "")] = route
        return found

    def test_every_route_is_classified(self):
        # A typo would drop the route from every sweep below without a sound.
        invalid = sorted(f"{key}: {kind!r}" for key, kind in ROUTES.items() if kind not in KINDS)
        assert not invalid, f"Unknown classification: {invalid}"
        actual = set(self._api_routes())
        unclassified = sorted(actual - set(ROUTES))
        stale = sorted(set(ROUTES) - actual)
        assert not unclassified, (
            f"New routes must be classified in ROUTES and covered below: {unclassified}"
        )
        assert not stale, f"ROUTES lists routes that no longer exist: {stale}"

    def test_every_customer_route_names_its_isolation_test(self):
        assert set(CUSTOMER_ISOLATION) == set(_routes(CUSTOMER))
        missing = sorted(
            name
            for name in set(CUSTOMER_ISOLATION.values())
            if not callable(getattr(TestCustomerIsolation, name, None))
        )
        assert not missing, f"CUSTOMER_ISOLATION names tests that do not exist: {missing}"

    def test_classification_matches_the_authentication_dependency(self):
        def dependency_names(dependant, acc=None) -> set[str]:
            acc = set() if acc is None else acc
            for dep in dependant.dependencies:
                if dep.call is not None:
                    acc.add(getattr(dep.call, "__name__", str(dep.call)))
                dependency_names(dep, acc)
            return acc

        wrong = []
        for key, route in self._api_routes().items():
            names = dependency_names(route.dependant)
            kind = ROUTES.get(key)
            if kind == OPERATOR and "require_admin" not in names:
                wrong.append(f"{key}: operator route without require_admin")
            if kind == CUSTOMER and ("get_current_user" not in names or "require_admin" in names):
                wrong.append(f"{key}: customer route must depend on get_current_user only")
            if kind in (PUBLIC, WEBHOOK, STUB) and names & {"get_current_user", "require_admin"}:
                wrong.append(f"{key}: classified {kind} but requires authentication")
        assert not wrong, wrong


class TestAnonymous:
    @pytest.mark.parametrize(("method", "path"), _routes(CUSTOMER) + _routes(OPERATOR))
    async def test_every_customer_and_operator_route_requires_a_token(
        self, client, monkeypatch, method, path
    ):
        monkeypatch.setattr(recurrences.settings, "RECURRING_BOOKINGS_ENABLED", True)
        resp = await _send(client, method, path, org_id=uuid.uuid4())
        assert resp.status_code == 401, f"{method} {path} -> {resp.status_code} {resp.text}"

    @pytest.mark.parametrize(("method", "path"), _routes(PUBLIC) + _routes(WEBHOOK) + _routes(STUB))
    async def test_no_public_webhook_or_stub_route_asks_for_a_token(self, client, method, path):
        # The dependency-name check above knows two names. This one does not care
        # how a route authenticates: a random id or an empty body may earn a 404,
        # 400 or 422, but never a demand for credentials.
        resp = await _send(client, method, path, org_id=uuid.uuid4())
        assert resp.status_code not in (401, 403), f"{method} {path} -> {resp.status_code}"

    @pytest.mark.parametrize(("method", "path"), _routes(WEBHOOK))
    async def test_a_webhook_acts_only_on_a_valid_provider_signature(
        self, client, world, db_session, payments, method, path
    ):
        # The provider signature is this class's credential, so not asking for a
        # token proves nothing. The same bytes that confirm a pending booking
        # once signed must change nothing unsigned or with a made-up signature.
        start, end = _slot(14)
        created = await client.post(
            f"{API}/bookings",
            json={
                "room_id": str(world.room_a.id),
                "start_time": start.isoformat(),
                "end_time": end.isoformat(),
            },
            headers=_as(world.cust_a),
        )
        assert created.status_code == 201, created.text
        booking_id = uuid.UUID(created.json()["booking"]["id"])
        booking = await _fresh(db_session, Booking, booking_id)
        payload = checkout_completed_event(
            session_id=booking.stripe_checkout_session_id,
            kind=CheckoutKind.booking,
            reference_id=booking.id,
            org_id=booking.org_id,
        )
        # Current timestamps, so the digest is what refuses them and not their
        # age: one digest is made up, the other is real but keyed with another
        # secret.
        other_secret = StubPaymentGateway(
            webhook_secret="whsec_not_the_configured_secret",
            currency="eur",
            success_url="http://test/success",
            cancel_url="http://test/cancel",
            checkout_base_url="http://test",
        )
        for forged in (
            {},
            {"Stripe-Signature": f"t={int(clock_time.time())},v1={'0' * 64}"},
            {"Stripe-Signature": other_secret.sign_payload(payload)},
        ):
            resp = await client.request(method, path, content=payload, headers=forged)
            assert resp.status_code == 400, resp.text
            booking = await _fresh(db_session, Booking, booking_id)
            assert booking.status is BookingStatus.pending
        signed = {"Stripe-Signature": payments.sign_payload(payload)}
        resp = await client.request(method, path, content=payload, headers=signed)
        assert resp.status_code == 200, resp.text
        booking = await _fresh(db_session, Booking, booking_id)
        assert booking.status is BookingStatus.confirmed

    async def test_series_routes_do_not_exist_while_the_flag_is_off(
        self, client, world, monkeypatch
    ):
        monkeypatch.setattr(recurrences.settings, "RECURRING_BOOKINGS_ENABLED", False)
        for method, path in _routes(CUSTOMER):
            if "/recurrences" not in path:
                continue
            for headers in ({}, _as(world.cust_a)):
                resp = await _send(client, method, path, headers=headers)
                assert resp.status_code == 404, f"{method} {path} -> {resp.status_code}"


class TestOperatorRoutesNeedAnOperatorOfThatOrg:
    async def _sweep(self, client, headers, org_id) -> list[str]:
        refused_wrongly = []
        for method, path in _routes(OPERATOR):
            resp = await _send(client, method, path, headers=headers, org_id=org_id)
            if resp.status_code != 403:
                refused_wrongly.append(f"{method} {path} -> {resp.status_code}")
        return refused_wrongly

    async def test_a_customer_of_the_org_is_refused(self, client, world):
        assert await self._sweep(client, _as(world.cust_a), world.org_a.id) == []

    async def test_a_customer_of_another_org_is_refused(self, client, world):
        assert await self._sweep(client, _as(world.cust_b), world.org_a.id) == []

    async def test_an_operator_of_another_org_is_refused(self, client, world):
        assert await self._sweep(client, _as(world.op_b, "admin"), world.org_a.id) == []

    async def test_operating_one_org_grants_nothing_in_another(self, client, world):
        # `dual` is an admin of A and only a customer of B.
        assert await self._sweep(client, _as(world.dual, "admin"), world.org_b.id) == []

    async def test_a_stale_owner_claim_in_the_token_grants_nothing(self, client, world):
        # The role claim is UI sugar; only the membership row decides (I3).
        assert await self._sweep(client, _as(world.cust_a, "owner"), world.org_a.id) == []

    async def test_control_the_orgs_own_operator_passes_the_gate(self, client, world):
        blocked = []
        for method, path in _routes(OPERATOR):
            resp = await _send(
                client, method, path, headers=_as(world.op_a, "owner"), org_id=world.org_a.id
            )
            if resp.status_code in (401, 403) or resp.status_code >= 500:
                blocked.append(f"{method} {path} -> {resp.status_code}")
        assert blocked == []


class TestOperatorCannotTouchAnotherOrgsResources:
    """Operator of A, passing their own org_id, aiming at B's rows: 404 and no change."""

    async def test_space(self, client, world, db_session):
        headers, org = _as(world.op_a, "owner"), world.org_a.id
        ids = {"space_id": world.space_b.id}
        rooms_before = await _count(db_session, Room, Room.space_id == world.space_b.id)
        for method, path in (
            ("PUT", f"{API}/admin/spaces/{{space_id}}"),
            ("DELETE", f"{API}/admin/spaces/{{space_id}}"),
            ("GET", f"{API}/admin/spaces/{{space_id}}/history"),
            ("GET", f"{API}/admin/spaces/{{space_id}}"),
            ("POST", f"{API}/admin/spaces/{{space_id}}/rooms"),
            ("PUT", f"{API}/admin/spaces/{{space_id}}/images/order"),
            ("DELETE", f"{API}/admin/spaces/{{space_id}}/images/{{image_id}}"),
        ):
            resp = await _send(client, method, path, headers=headers, org_id=org, ids=ids)
            assert resp.status_code == 404, f"{method} {path} -> {resp.status_code} {resp.text}"
        space = await _fresh(db_session, Space, world.space_b.id)
        assert (space.name, space.is_active, space.org_id) == ("Space b", True, world.org_b.id)
        assert await _count(db_session, Room, Room.space_id == world.space_b.id) == rooms_before

    async def test_room_and_availability(self, client, world, db_session):
        headers, org = _as(world.op_a, "owner"), world.org_a.id
        ids = {"room_id": world.room_b.id}
        for method, path in (
            ("PUT", f"{API}/admin/rooms/{{room_id}}"),
            ("GET", f"{API}/admin/rooms/{{room_id}}/availability"),
            ("POST", f"{API}/admin/rooms/{{room_id}}/availability"),
            ("PUT", f"{API}/admin/rooms/{{room_id}}/images/order"),
            ("DELETE", f"{API}/admin/rooms/{{room_id}}/images/{{image_id}}"),
            ("GET", f"{API}/admin/rooms/{{room_id}}/blocks"),
            ("POST", f"{API}/admin/rooms/{{room_id}}/blocks"),
            ("PUT", f"{API}/admin/rooms/{{room_id}}/blocks/{{block_id}}"),
            ("DELETE", f"{API}/admin/rooms/{{room_id}}/blocks/{{block_id}}"),
            ("GET", f"{API}/admin/rooms/{{room_id}}/history"),
            ("DELETE", f"{API}/admin/rooms/{{room_id}}"),
            ("DELETE", f"{API}/admin/rooms/{{room_id}}/availability/{{rule_id}}"),
            ("GET", f"{API}/admin/rooms/{{room_id}}"),
            ("POST", f"{API}/admin/rooms/{{room_id}}/duplicate"),
            ("POST", f"{API}/admin/rooms/{{room_id}}/availability/copy-to-all-days"),
        ):
            resp = await _send(client, method, path, headers=headers, org_id=org, ids=ids)
            assert resp.status_code == 404, f"{method} {path} -> {resp.status_code} {resp.text}"
        room = await _fresh(db_session, Room, world.room_b.id)
        assert room.hourly_rate == Decimal("11.00")
        rules = await _count(db_session, AvailabilityRule, AvailabilityRule.room_id == room.id)
        assert rules == 6

    async def test_booking(self, client, world, db_session):
        for method, path in (
            ("PUT", f"{API}/admin/bookings/{{booking_id}}"),
            ("GET", f"{API}/admin/bookings/{{booking_id}}/history"),
            ("DELETE", f"{API}/admin/bookings/{{booking_id}}"),
            ("GET", f"{API}/admin/bookings/{{booking_id}}"),
        ):
            resp = await _send(
                client,
                method,
                path,
                headers=_as(world.op_a, "owner"),
                org_id=world.org_a.id,
                ids={"booking_id": world.booking_b.id},
            )
            assert resp.status_code == 404, f"{method} {path} -> {resp.status_code} {resp.text}"
        booking = await _fresh(db_session, Booking, world.booking_b.id)
        assert booking.status is BookingStatus.confirmed

    async def test_package(self, client, world, db_session):
        for method, path in (
            ("PUT", f"{API}/admin/packages/{{package_id}}"),
            ("GET", f"{API}/admin/packages/{{package_id}}/history"),
            ("DELETE", f"{API}/admin/packages/{{package_id}}"),
            ("GET", f"{API}/admin/packages/{{package_id}}"),
        ):
            resp = await _send(
                client,
                method,
                path,
                headers=_as(world.op_a, "owner"),
                org_id=world.org_a.id,
                ids={"package_id": world.package_b.id},
            )
            assert resp.status_code == 404, f"{method} {path} -> {resp.status_code} {resp.text}"
        package = await _fresh(db_session, Package, world.package_b.id)
        assert (package.price, package.is_active) == (Decimal("100.00"), True)

    async def test_user_and_purchase(self, client, world, db_session):
        # A05/A06: B's customer and B's purchase are invisible to A's operator,
        # whatever the route — and nothing about them changes.
        headers, org = _as(world.op_a, "owner"), world.org_a.id
        ids = {"user_id": world.cust_b.id, "purchase_id": world.purchase_b.id}
        for method, path in (
            ("GET", f"{API}/admin/users/{{user_id}}"),
            ("PUT", f"{API}/admin/users/{{user_id}}/role"),
            ("POST", f"{API}/admin/users/{{user_id}}/complimentary-hours"),
            ("POST", f"{API}/admin/users/{{user_id}}/password-reset"),
            ("POST", f"{API}/admin/users/{{user_id}}/set-password"),
            ("PUT", f"{API}/admin/purchases/{{purchase_id}}/expiry"),
            ("GET", f"{API}/admin/users/{{user_id}}/history"),
            ("GET", f"{API}/admin/purchases/{{purchase_id}}/history"),
            ("POST", f"{API}/admin/users/{{user_id}}/anonymise"),
            ("DELETE", f"{API}/admin/users/{{user_id}}"),
            ("DELETE", f"{API}/admin/users/{{user_id}}/membership"),
            ("PUT", f"{API}/admin/purchases/{{purchase_id}}"),
            ("DELETE", f"{API}/admin/purchases/{{purchase_id}}"),
            ("PUT", f"{API}/admin/users/{{user_id}}"),
            ("GET", f"{API}/admin/purchases/{{purchase_id}}"),
            ("POST", f"{API}/admin/purchases/{{purchase_id}}/adjust"),
        ):
            resp = await _send(client, method, path, headers=headers, org_id=org, ids=ids)
            assert resp.status_code == 404, f"{method} {path} -> {resp.status_code} {resp.text}"
        purchase = await _fresh(db_session, UserPackagePurchase, world.purchase_b.id)
        assert purchase.expires_at == world.purchase_b.expires_at
        member = await db_session.scalar(
            select(OrganizationMember).where(
                OrganizationMember.user_id == world.cust_b.id,
                OrganizationMember.org_id == world.org_b.id,
            )
        )
        assert member.role is MemberRole.member
        purchases = await _count(
            db_session, UserPackagePurchase, UserPackagePurchase.user_id == world.cust_b.id
        )
        assert purchases == 1

    async def test_filtering_bookings_by_another_orgs_room_leaks_nothing(self, client, world):
        resp = await client.get(
            f"{API}/admin/bookings",
            params={"org_id": str(world.org_a.id), "room_id": str(world.room_b.id)},
            headers=_as(world.op_a, "owner"),
        )
        assert resp.status_code == 200, resp.text
        assert resp.json()["bookings"] == []
        assert resp.json()["total"] == 0


class TestOperatorListsAreScoped:
    async def test_every_list_returns_only_the_orgs_rows(self, client, world, db_session):
        headers, params = _as(world.op_a, "owner"), {"org_id": str(world.org_a.id)}
        # A second, cancelled booking in B makes every dashboard metric differ
        # between A alone and both orgs together, occupancy included.
        start, end = _slot(16)
        db_session.add(
            Booking(
                org_id=world.org_b.id,
                room_id=world.room_b.id,
                user_id=world.cust_b.id,
                start_time=start,
                end_time=end,
                duration_hours=Decimal("1.00"),
                total_amount=Decimal("22.00"),
                status=BookingStatus.cancelled,
                payment_method=PaymentMethod.hourly,
            )
        )
        await db_session.commit()

        async def get(path: str) -> dict:
            resp = await client.get(f"{API}/admin/{path}", params=params, headers=headers)
            assert resp.status_code == 200, resp.text
            return resp.json()

        assert [s["id"] for s in (await get("spaces"))["spaces"]] == [str(world.space_a.id)]
        bookings = (await get("bookings"))["bookings"]
        assert [b["id"] for b in bookings] == [str(world.booking_a.id)]
        assert [p["id"] for p in (await get("packages"))["packages"]] == [str(world.package_a.id)]
        # A05: the users list is the org's members, operator included — and
        # nobody from org B.
        assert {u["id"] for u in (await get("users"))["users"]} == {
            str(world.cust_a.id),
            str(world.cust_a2.id),
            str(world.op_a.id),
            str(world.dual.id),
        }
        # I03: money is counted at `paid_at`; A's booking was paid just now,
        # B's cancelled one too (its 22 € must stay in B).
        now = datetime.now(tz=UTC)
        for row in await db_session.scalars(
            select(Booking).where(Booking.room_id.in_([world.room_a.id, world.room_b.id]))
        ):
            row.paid_at = now
        await db_session.commit()
        dashboard = await get("dashboard")
        month = dashboard.pop("this_month")
        assert dashboard == {
            "total_bookings": 1,
            "total_revenue": "11.00",
            "occupancy_rate": 100.0,
            "active_users": 1,
        }
        assert month["received_total"] == "11.00"
        assert month["hourly"] == {"count": 1, "amount": "11.00", "hours": "1.00"}


class TestCustomerIsolation:
    async def test_invoices_are_only_my_own(self, client, world, db_session):
        # I05: an invoice issued to A is listed and downloadable by A alone;
        # for B, and for A's operator on the customer route, it is a 404.
        from datetime import date
        from decimal import Decimal

        from app.media import get_media_storage, invoice_pdf_key
        from app.models.invoice import Invoice

        invoice = Invoice(
            org_id=world.org_a.id,
            user_id=world.cust_a.id,
            number="FT 2026/1",
            issued_at=date(2026, 10, 1),
            period_from=date(2026, 9, 1),
            period_to=date(2026, 9, 30),
            amount=Decimal("11.00"),
            hours=Decimal("1.00"),
        )
        db_session.add(invoice)
        await db_session.flush()
        invoice.pdf_key = invoice_pdf_key(world.org_a.id, invoice.id)
        await get_media_storage().save(invoice.pdf_key, b"%PDF-1.4\n%%EOF\n")
        await db_session.commit()

        mine = await client.get(f"{API}/invoices/me", headers=_as(world.cust_a))
        assert [i["number"] for i in mine.json()["invoices"]] == ["FT 2026/1"]
        resp = await client.get(f"{API}/invoices/{invoice.id}/pdf", headers=_as(world.cust_a))
        assert resp.status_code == 200 and resp.content.startswith(b"%PDF-")
        for other in (world.cust_b, world.op_a):
            assert (await client.get(f"{API}/invoices/me", headers=_as(other))).json() == {
                "invoices": []
            }
            resp = await client.get(f"{API}/invoices/{invoice.id}/pdf", headers=_as(other))
            assert resp.status_code == 404

    async def test_billing_details_are_only_my_own(self, client, world):
        # I04: the route addresses the caller and nobody else — a customer
        # of another org, and an operator, read and write only their own.
        resp = await client.put(
            f"{API}/auth/me/billing",
            json={"tax_id": "123456789", "billing_name": "A", "billing_address": "R. 1"},
            headers=_as(world.cust_a),
        )
        assert resp.status_code == 200, resp.text
        for other in (world.cust_b, world.op_a):
            resp = await client.get(f"{API}/auth/me/billing", headers=_as(other))
            assert resp.status_code == 200, resp.text
            assert resp.json()["billing"]["tax_id"] is None
        resp = await client.put(
            f"{API}/auth/me/billing", json={"tax_id": "999999990"}, headers=_as(world.cust_b)
        )
        assert resp.status_code == 200, resp.text
        mine = await client.get(f"{API}/auth/me/billing", headers=_as(world.cust_a))
        assert mine.json()["billing"]["tax_id"] == "123456789"

    async def test_nobody_else_can_cancel_or_pay_a_customers_booking(
        self, client, world, db_session, payments
    ):
        # `op_a` runs the booking's own org: operators act through /admin, and
        # that role must never stand in for ownership here.
        for other, claim in (
            (world.cust_a2, "member"),
            (world.cust_b, "member"),
            (world.op_b, "admin"),
            (world.op_a, "owner"),
        ):
            for method, path in (
                ("DELETE", f"{API}/bookings/{{booking_id}}"),
                ("POST", f"{API}/bookings/{{booking_id}}/checkout"),
            ):
                resp = await _send(
                    client,
                    method,
                    path,
                    headers=_as(other, claim),
                    ids={"booking_id": world.booking_a.id},
                )
                assert resp.status_code == 403, f"{other.email} {method} -> {resp.status_code}"
        booking = await _fresh(db_session, Booking, world.booking_a.id)
        assert booking.status is BookingStatus.confirmed
        assert booking.stripe_checkout_session_id is None

    async def test_nobody_else_can_cancel_a_customers_purchase(self, client, world, db_session):
        # B68: "Cancelar" on a pending purchase is the holder's alone; the
        # org's operators act through /admin and never stand in for them.
        for other, claim in (
            (world.cust_a2, "member"),
            (world.cust_b, "member"),
            (world.op_b, "admin"),
            (world.op_a, "owner"),
        ):
            resp = await _send(
                client,
                "POST",
                f"{API}/packages/purchases/{{purchase_id}}/cancel",
                headers=_as(other, claim),
                ids={"purchase_id": world.purchase_a.id},
            )
            assert resp.status_code == 403, f"{other.email} -> {resp.status_code}"
        purchase = await _fresh(db_session, UserPackagePurchase, world.purchase_a.id)
        assert purchase.status is PurchaseStatus.active

    async def test_access_is_only_my_own(self, client, world, db_session, monkeypatch):
        """L01: a customer sees and rotates only their own door PIN."""
        import json

        from app import access as access_service
        from app.config import settings

        space_id = world.room_a.space_id
        monkeypatch.setattr(settings, "NUKI_DEVICE_ID_MAP", json.dumps({str(space_id): "lock-iso"}))
        await access_service.ensure_customer_access(
            db_session, user_id=world.cust_a.id, org_id=world.org_a.id, space_id=space_id
        )
        await db_session.commit()

        mine = await client.get(f"{API}/access/me", headers=_as(world.cust_a))
        assert mine.json()["access"]["status"] == "active"
        assert mine.json()["access"]["pin"]
        # A different customer has no access of their own and never sees mine.
        other = await client.get(f"{API}/access/me", headers=_as(world.cust_a2))
        assert other.json()["access"] == {
            "status": "none",
            "pin": None,
            "rotated_at": None,
            "devices": [],
        }
        # Rotation only works on the caller's own code.
        assert (
            await client.post(f"{API}/access/me/rotate", headers=_as(world.cust_a))
        ).status_code == 200
        assert (
            await client.post(f"{API}/access/me/rotate", headers=_as(world.cust_a2))
        ).status_code == 404

    async def test_access_history_is_only_mine(self, client, world, db_session):
        """L02: a customer's door history shows only their own events."""
        from datetime import UTC, datetime

        from app.models.lock_event import LockEventRow

        db_session.add(
            LockEventRow(
                org_id=world.org_a.id,
                device_id="lock-iso",
                nuki_event_id=f"evt-{uuid.uuid4().hex}",
                occurred_at=datetime.now(tz=UTC),
                kind="keypad_unlock",
                user_id=world.cust_a.id,
            )
        )
        await db_session.commit()
        mine = await client.get(f"{API}/access/me/history", headers=_as(world.cust_a))
        assert mine.status_code == 200
        assert len(mine.json()["events"]) == 1
        other = await client.get(f"{API}/access/me/history", headers=_as(world.cust_a2))
        assert other.json()["events"] == []

    async def test_my_lists_contain_only_my_rows(self, client, world):
        for user, org, bookings, purchases in (
            (world.cust_a, world.org_a, [world.booking_a.id], [world.purchase_a.id]),
            (world.cust_a2, world.org_a, [], []),
            (world.cust_b, world.org_b, [world.booking_b.id], [world.purchase_b.id]),
        ):
            me = await client.get(f"{API}/auth/me", headers=_as(user))
            orgs = await client.get(f"{API}/auth/memberships", headers=_as(user))
            assert me.json()["id"] == str(user.id)
            assert [(m["org_id"], m["role"]) for m in orgs.json()["memberships"]] == [
                (str(org.id), "member")
            ]
            mine = await client.get(f"{API}/bookings/me", headers=_as(user))
            packs = await client.get(f"{API}/packages/me", headers=_as(user))
            assert [b["id"] for b in mine.json()["bookings"]] == [str(i) for i in bookings]
            assert [p["id"] for p in packs.json()["purchases"]] == [str(i) for i in purchases]

    async def test_enrolling_joins_only_the_configured_org_as_a_member(
        self, client, world, db_session, monkeypatch
    ):
        monkeypatch.setattr(settings, "CUSTOMER_ENROLLMENT_ORG_SLUG", world.org_a.slug)
        monkeypatch.setattr(settings, "CUSTOMER_ENROLLMENT_ENABLED", True)
        hostile = {
            "org_id": str(world.org_b.id),
            "user_id": str(world.cust_a2.id),
            "role": "owner",
        }

        async def memberships(user: User) -> list[tuple[uuid.UUID, MemberRole]]:
            rows = await db_session.execute(
                select(OrganizationMember.org_id, OrganizationMember.role)
                .where(OrganizationMember.user_id == user.id)
                .order_by(OrganizationMember.role)
            )
            return sorted(rows.all(), key=lambda row: str(row[0]))

        before_a2 = await memberships(world.cust_a2)
        resp = await client.post(f"{API}/auth/enroll", json=hostile, headers=_as(world.cust_b))
        assert resp.status_code == 200, resp.text
        assert await memberships(world.cust_b) == sorted(
            [(world.org_a.id, MemberRole.member), (world.org_b.id, MemberRole.member)],
            key=lambda row: str(row[0]),
        )
        assert await memberships(world.cust_a2) == before_a2
        # Enrolling again never downgrades the org's own operator.
        resp = await client.post(f"{API}/auth/enroll", json=hostile, headers=_as(world.op_a))
        assert resp.status_code == 200, resp.text
        assert await memberships(world.op_a) == [(world.org_a.id, MemberRole.owner)]

    async def test_a_customer_cannot_book_a_room_of_an_org_they_do_not_belong_to(
        self, client, world, db_session, payments
    ):
        start, end = _slot(12)
        resp = await client.post(
            f"{API}/bookings",
            json={
                "room_id": str(world.room_b.id),
                "start_time": start.isoformat(),
                "end_time": end.isoformat(),
            },
            headers=_as(world.cust_a),
        )
        assert resp.status_code == 403, resp.text
        assert await _count(db_session, Booking, Booking.user_id == world.cust_a.id) == 1

    async def test_a_customer_cannot_start_a_series_in_an_org_they_do_not_belong_to(
        self, client, world, db_session, monkeypatch
    ):
        monkeypatch.setattr(recurrences.settings, "RECURRING_BOOKINGS_ENABLED", True)
        start, end = _slot(13)
        body = {
            "room_id": str(world.room_b.id),
            "start_time": start.isoformat(),
            "end_time": end.isoformat(),
            "until_date": (start.date() + timedelta(days=14)).isoformat(),
        }
        resp = await client.post(f"{API}/recurrences", json=body, headers=_as(world.cust_a))
        assert resp.status_code == 403, resp.text
        assert await _count(db_session, RecurrenceRule) == 0
        assert await _count(db_session, Booking, Booking.user_id == world.cust_a.id) == 1
        # Control: the same body from a member of that org is a valid series.
        resp = await client.post(f"{API}/recurrences", json=body, headers=_as(world.cust_b))
        assert resp.status_code == 201, resp.text

    async def test_a_purchase_is_bound_to_the_packages_org_and_to_membership(
        self, client, world, db_session, payments
    ):
        url = f"{API}/packages/{world.package_b.id}/purchase"
        # B's package presented as if it were A's: not found in A.
        resp = await client.post(
            url, json={"org_id": str(world.org_a.id)}, headers=_as(world.cust_a)
        )
        assert resp.status_code == 404, resp.text
        # B's package in B, by someone who is not a member of B.
        resp = await client.post(
            url, json={"org_id": str(world.org_b.id)}, headers=_as(world.cust_a)
        )
        assert resp.status_code == 403, resp.text
        owned = await _count(
            db_session, UserPackagePurchase, UserPackagePurchase.user_id == world.cust_a.id
        )
        assert owned == 1

    async def test_another_customers_series_cannot_be_edited_or_cancelled(
        self, client, world, db_session, monkeypatch
    ):
        monkeypatch.setattr(recurrences.settings, "RECURRING_BOOKINGS_ENABLED", True)
        start, end = _slot(15)
        rule = RecurrenceRule(
            org_id=world.org_a.id,
            room_id=world.room_a.id,
            user_id=world.cust_a.id,
            frequency=RecurrenceFrequency.weekly,
            start_time=start,
            end_time=end,
            until_date=date.fromordinal(start.date().toordinal() + 14),
            is_active=True,
        )
        db_session.add(rule)
        await db_session.commit()
        body = {"start_time": start.isoformat(), "end_time": end.isoformat()}
        for other, claim in (
            (world.cust_a2, "member"),
            (world.cust_b, "member"),
            (world.op_a, "owner"),
        ):
            headers = _as(other, claim)
            put = await client.put(f"{API}/recurrences/{rule.id}", json=body, headers=headers)
            delete = await client.delete(f"{API}/recurrences/{rule.id}", headers=headers)
            assert (put.status_code, delete.status_code) == (403, 403), (put.text, delete.text)
        assert (await _fresh(db_session, RecurrenceRule, rule.id)).is_active is True

    async def test_a_dual_role_user_operates_only_where_they_are_an_operator(self, client, world):
        headers = _as(world.dual, "admin")
        in_a = await client.get(
            f"{API}/admin/spaces", params={"org_id": str(world.org_a.id)}, headers=headers
        )
        in_b = await client.get(
            f"{API}/admin/spaces", params={"org_id": str(world.org_b.id)}, headers=headers
        )
        assert (in_a.status_code, in_b.status_code) == (200, 403)


class TestClientSuppliedFieldsAreIgnored:
    async def test_a_booking_takes_owner_org_status_and_price_from_the_server(
        self, client, world, db_session, payments
    ):
        start, end = _slot(12)
        hold = timedelta(minutes=settings.BOOKING_HOLD_MINUTES)
        before = datetime.now(tz=UTC)
        resp = await client.post(
            f"{API}/bookings",
            json={
                "room_id": str(world.room_a.id),
                "start_time": start.isoformat(),
                "end_time": end.isoformat(),
                "user_id": str(world.cust_b.id),
                "org_id": str(world.org_b.id),
                "status": "confirmed",
                "total_amount": "0.00",
                "duration_hours": "0",
                "hold_expires_at": "2099-01-01T00:00:00Z",
                "package_purchase_id": str(world.purchase_b.id),
                "stripe_checkout_session_id": "cs_forged",
            },
            headers=_as(world.cust_a),
        )
        assert resp.status_code == 201, resp.text
        booking = await _fresh(db_session, Booking, uuid.UUID(resp.json()["booking"]["id"]))
        assert booking.user_id == world.cust_a.id
        assert booking.org_id == world.org_a.id
        assert booking.status is BookingStatus.pending
        assert booking.total_amount == Decimal("11.00")
        assert booking.duration_hours == Decimal("1.00")
        assert booking.package_purchase_id is None
        assert booking.stripe_checkout_session_id != "cs_forged"
        assert booking.hold_expires_at is not None
        assert before + hold <= booking.hold_expires_at <= datetime.now(tz=UTC) + hold

    async def test_an_operator_update_cannot_move_a_row_to_another_org(
        self, client, world, db_session
    ):
        headers, params = _as(world.op_a, "owner"), {"org_id": str(world.org_a.id)}
        hostile = {"org_id": str(world.org_b.id), "id": str(uuid.uuid4())}
        space = await client.put(
            f"{API}/admin/spaces/{world.space_a.id}",
            params=params,
            json={**hostile, "name": "Renamed"},
            headers=headers,
        )
        room = await client.put(
            f"{API}/admin/rooms/{world.room_a.id}",
            params=params,
            json={**hostile, "space_id": str(world.space_b.id), "capacity": 5},
            headers=headers,
        )
        package = await client.put(
            f"{API}/admin/packages/{world.package_a.id}",
            params=params,
            json={**hostile, "price": "90.00"},
            headers=headers,
        )
        assert (space.status_code, room.status_code, package.status_code) == (200, 200, 200)
        fresh_space = await _fresh(db_session, Space, world.space_a.id)
        fresh_room = await _fresh(db_session, Room, world.room_a.id)
        fresh_package = await _fresh(db_session, Package, world.package_a.id)
        assert (fresh_space.org_id, fresh_space.name) == (world.org_a.id, "Renamed")
        assert (fresh_room.org_id, fresh_room.space_id) == (world.org_a.id, world.space_a.id)
        assert fresh_room.capacity == 5
        assert (fresh_package.org_id, fresh_package.price) == (world.org_a.id, Decimal("90.00"))

    async def test_registration_cannot_choose_a_role_or_an_org(
        self, client, world, db_session, monkeypatch
    ):
        monkeypatch.setattr(settings, "CUSTOMER_ENROLLMENT_ORG_SLUG", world.org_a.slug)
        monkeypatch.setattr(settings, "CUSTOMER_ENROLLMENT_ENABLED", True)
        resp = await client.post(
            f"{API}/auth/register",
            json={
                "email": "newcomer@test.com",
                "password": "Senha-2026x",
                "name": "Newcomer",
                "role": "owner",
                "is_admin": True,
                "org_id": str(world.org_b.id),
            },
        )
        assert resp.status_code == 201, resp.text
        assert resp.json()["role"] == "member"
        user_id = uuid.UUID(resp.json()["user"]["id"])
        rows = await db_session.execute(
            select(OrganizationMember.org_id, OrganizationMember.role).where(
                OrganizationMember.user_id == user_id
            )
        )
        assert rows.all() == [(world.org_a.id, MemberRole.member)]

    async def test_operator_registration_cannot_choose_a_role_or_an_org(
        self, client, world, db_session
    ):
        resp = await client.post(
            f"{API}/auth/register/operator",
            json={
                "email": "new-operator@test.com",
                "password": "Senha-2026x",
                "name": "New Operator",
                "role": "member",
                "org_id": str(world.org_a.id),
                "org_slug": world.org_a.slug,
            },
        )
        assert resp.status_code == 201, resp.text
        user_id = uuid.UUID(resp.json()["user"]["id"])
        rows = (
            await db_session.execute(
                select(OrganizationMember.org_id, OrganizationMember.role).where(
                    OrganizationMember.user_id == user_id
                )
            )
        ).all()
        # Owner of a brand-new org, and nothing in anyone else's.
        assert [role for _, role in rows] == [MemberRole.owner]
        assert rows[0][0] not in (world.org_a.id, world.org_b.id)
