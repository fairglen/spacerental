import uuid
from datetime import UTC, datetime
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    field_validator,
    model_validator,
)

from app.models.booking import BookingStatus, PaymentMethod
from app.schemas.bounds import Money, Notes, before_latest_instant
from app.schemas.package import BookingPackageDebitOut
from app.schemas.space import RoomOut, RoomSummary
from app.schemas.user import UserOut


class BookingOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    org_id: uuid.UUID
    room_id: uuid.UUID
    user_id: uuid.UUID
    start_time: datetime
    end_time: datetime
    duration_hours: Decimal
    # For `hourly` and `mixed`, the money charged; for `package`, the slot's
    # value (no charge — the pack was paid for earlier).
    total_amount: Decimal
    # U05: the price of one hour when the booking was made — what a
    # cancellation credit is computed with, whatever the price is today.
    hourly_rate: Decimal | None = None
    # Hours of this booking paid with prepaid pack hours (C13): 0 for
    # `hourly`, the whole duration for `package`, in between for `mixed`.
    package_hours_used: Decimal = Decimal(0)
    status: BookingStatus
    payment_method: PaymentMethod
    notes: str | None
    # Non-null when this booking is one occurrence of a recurring series.
    recurrence_rule_id: uuid.UUID | None = None
    # C03: deadline of an unpaid hold (see the model); None when it never expires.
    hold_expires_at: datetime | None = None
    created_at: datetime
    updated_at: datetime
    room: RoomOut | None = None
    user: UserOut | None = None
    # Not a DB column (see app/locks.py's module docstring on persistence).
    # Populated from the lock gateway's in-memory table by
    # `app.locks.attach_access_codes` before validation; `None` if this
    # booking has no code issued (not confirmed yet, or Seam best-effort
    # issuance failed — Epic 3.3).
    access_code: str | None = None


# What a customer may ask for. `manual` is deliberately absent: it means "paid
# outside the platform" and only an operator can say that (A01).
CustomerPaymentMethod = Literal["hourly", "package", "mixed"]


def _require_timezone(value: datetime) -> datetime:
    """Reject naive datetimes instead of silently assuming a zone."""
    # `tzinfo is not None` isn't sufficient: some non-standard tzinfo
    # implementations attach a `tzinfo` object whose `utcoffset()` still
    # returns `None`.
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("must include timezone information (e.g. a UTC offset)")
    return before_latest_instant(value.astimezone(UTC))


class BookingCreate(BaseModel):
    room_id: uuid.UUID
    start_time: datetime
    end_time: datetime
    notes: Notes | None = None
    payment_method: CustomerPaymentMethod = "hourly"

    @field_validator("start_time", "end_time")
    @classmethod
    def _require_timezone(cls, value: datetime) -> datetime:
        """Reject naive datetimes instead of silently assuming a zone.

        Unlike `RecurrenceCreate` (which treats a naive instant as UTC, C05
        left that path untouched), a booking is a paid, customer-facing
        commitment: a client that omits its offset is more likely confused
        about local vs. UTC than deliberately meaning UTC, so this makes the
        client be explicit rather than guessing on its behalf. Storage and
        comparisons remain UTC (CLAUDE.md §9); R01 will move wall-time
        semantics to Europe/Lisbon.
        """
        # `tzinfo is not None` isn't sufficient: some non-standard tzinfo
        # implementations attach a `tzinfo` object whose `utcoffset()` still
        # returns `None`. `astimezone(UTC)` treats that the same as a naive
        # datetime would deserve to be treated — reject it here with the same
        # clear message, rather than let it raise its own unrelated
        # `ValueError` inside `astimezone`.
        return _require_timezone(value)


class BookingCheckoutOut(BaseModel):
    """POST /bookings response: the created booking plus the Checkout URL the
    client must send the user to in order to confirm it.

    `checkout_url` is null when nothing is left to pay — a booking redeemed
    against prepaid package hours comes back already `confirmed`.
    """

    booking: BookingOut
    checkout_url: str | None = None


class AdminBookingOut(BookingOut):
    """What an operator sees: the customer's view plus the private note (A01)
    and, for a booking paid with pack hours, which purchases gave what (H02).
    Empty when the booking holds no hours (or the route did not load them)."""

    admin_note: str | None = None
    package_debits: list[BookingPackageDebitOut] = []

    @field_validator("package_debits")
    @classmethod
    def _draw_order(cls, debits: list[BookingPackageDebitOut]) -> list[BookingPackageDebitOut]:
        # Soonest-expiring first: the order the hours were drawn in.
        def key(d: BookingPackageDebitOut):
            return (d.expires_at is None, d.expires_at, str(d.purchase_id))

        return sorted(debits, key=key)


# P2.2: the list shapes. A row in a list carries its room as a summary — the
# full RoomOut, with its photos and opening windows, made every row ≈2.3 KB
# and GET /bookings/me 80 KB for 34 rows. The single-booking routes (create,
# resume, detail) keep BookingOut / AdminBookingOut with the full room.
class BookingListOut(BookingOut):
    room: RoomSummary | None = None
    # Nothing in a list reads it; 47 bytes a row.
    updated_at: datetime | None = Field(default=None, exclude=True)


class AdminBookingListOut(AdminBookingOut):
    room: RoomSummary | None = None
    updated_at: datetime | None = Field(default=None, exclude=True)


# The optionals a list row leaves out when null — the client types allow their
# absence and nothing reads them from a list. `access_code` is NOT among them:
# its null is the statement "no code for this booking" (the e2e suite and the
# dashboard read it as such).
OMIT_WHEN_NULL = ("notes", "hold_expires_at", "recurrence_rule_id", "user", "admin_note")


def list_row(model: BookingOut) -> dict:
    """A booking as one row of a list (P2.2): the JSON shape, minus the null
    optionals in OMIT_WHEN_NULL — and minus `hourly_rate` unless it says
    something the row's room does not (U05)."""
    data = model.model_dump(mode="json")
    for key in OMIT_WHEN_NULL:
        if data.get(key) is None:
            data.pop(key, None)
    # U05: a row names its own price only when it is not the room's current
    # one, i.e. the booking was made before a price change. Otherwise the
    # room summary already carries the number, and 22 bytes on every row is
    # what P2.2 took out. Clients read `booking.hourly_rate ??
    # booking.room.hourly_rate`; the single-booking routes always send it.
    own = data.get("hourly_rate")
    current = (data.get("room") or {}).get("hourly_rate")
    if own is None or (current is not None and Decimal(own) == Decimal(current)):
        data.pop("hourly_rate", None)
    return data


class CancellationCreditOut(BaseModel):
    """The hour credit a cancelled paid booking left in the bank (K01)."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    hours_total: Decimal
    hours_remaining: Decimal
    status: str
    expires_at: datetime


class AdminBookingDetailOut(AdminBookingOut):
    """GET /admin/bookings/{id} (G04): plus the provider's session id, so the
    operator can find the payment. Never in a customer response."""

    stripe_checkout_session_id: str | None = None
    # K01: the credit this booking's cancellation created, if any.
    cancellation_credit: CancellationCreditOut | None = None


class BookingStatusUpdate(BaseModel):
    """PUT /admin/bookings/{id}: any combination of a status change, a move
    (time and/or room), the notes, and the price override (A01, G04).
    Omitted = unchanged. A new `total_amount` needs a `reason`: no money
    moves, the trail says why."""

    status: BookingStatus | None = None
    start_time: datetime | None = None
    end_time: datetime | None = None
    room_id: uuid.UUID | None = None
    admin_note: Notes | None = None
    notes: Notes | None = None
    total_amount: Money | None = None
    # K01: cancelling a paid booking puts its hours in the customer's bank.
    # Unticking needs a reason (the trail says why the customer gets nothing).
    credit_hours: bool = True
    reason: (
        Annotated[str, StringConstraints(min_length=1, max_length=2000, strip_whitespace=True)]
        | None
    ) = None

    @field_validator("start_time", "end_time")
    @classmethod
    def _tz(cls, value: datetime | None) -> datetime | None:
        return None if value is None else _require_timezone(value)

    @model_validator(mode="after")
    def _something_to_do(self):
        if not self.model_fields_set:
            raise ValueError("nothing to change")
        if "total_amount" in self.model_fields_set and (
            self.total_amount is None or self.reason is None
        ):
            raise ValueError("a reason is required to change the amount")
        if self.credit_hours is False and self.reason is None:
            raise ValueError("a reason is required to cancel without crediting the hours")
        return self

    @property
    def moves(self) -> bool:
        return any(f in self.model_fields_set for f in ("start_time", "end_time", "room_id"))


class AdminBookingCreate(BaseModel):
    """POST /admin/bookings: a booking made by the operator for a customer,
    paid or arranged outside the platform (`manual`)."""

    user_id: uuid.UUID
    room_id: uuid.UUID
    start_time: datetime
    end_time: datetime
    admin_note: Notes | None = None
    notes: Notes | None = None

    @field_validator("start_time", "end_time")
    @classmethod
    def _tz(cls, value: datetime) -> datetime:
        return _require_timezone(value)


class MarkPaidBody(BaseModel):
    # Required and non-empty: "why was this marked paid" is the audit trail
    # until O05 exists.
    reason: Annotated[str, StringConstraints(min_length=1, max_length=2000, strip_whitespace=True)]
