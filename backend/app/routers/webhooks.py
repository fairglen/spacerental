import uuid

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app import clock, email, package_hours
from app.access import try_ensure_customer_access
from app.booking_validity import expire_stale_holds, has_conflicting_booking, is_lost_slot_race
from app.database import get_db
from app.email import EmailGateway, get_email_gateway
from app.i18n import normalize_locale
from app.locks import LockGateway, get_lock_gateway
from app.models.booking import Booking, BookingStatus
from app.models.package import PurchaseStatus, UserPackagePurchase
from app.models.space import Room
from app.payments import (
    CheckoutKind,
    CheckoutSessionInfo,
    InvalidWebhookPayloadError,
    InvalidWebhookSignatureError,
    PaymentGateway,
    get_payment_gateway,
)

router = APIRouter(prefix="/webhooks", tags=["webhooks"])

CHECKOUT_COMPLETED = "checkout.session.completed"
CHECKOUT_EXPIRED = "checkout.session.expired"


async def expire_pending_hold(db: AsyncSession, session_id: str, now) -> bool:
    """A customer backed out of Checkout, or Stripe expired the session: the
    unpaid hold is fast-forwarded to the same `expired` state a lapsed hold
    reaches (C03 decision 5) — the slot frees up, and the customer can still
    "Pagar agora" later if it is free. Idempotent: a hold that is no longer
    `pending` is left alone."""
    result = await db.execute(
        select(Booking)
        .where(
            Booking.stripe_checkout_session_id == session_id,
            Booking.status == BookingStatus.pending,
            Booking.hold_expires_at.is_not(None),
        )
        # Serialised with the completion path: after waiting on its lock the
        # row is re-read and, once confirmed, no longer matches.
        .with_for_update()
    )
    booking = result.scalar_one_or_none()
    if booking is None:
        return False
    # A mixed hold reserved pack hours; letting go returns them (C13).
    await package_hours.settle_status_change(
        db, booking, previous=booking.status, new=BookingStatus.expired, now=now
    )
    booking.hold_expires_at = now
    booking.status = BookingStatus.expired
    return True


async def cancel_pending_purchase(db: AsyncSession, session_id: str) -> bool:
    """B68: a pack purchase whose Checkout was cancelled or expired is
    `cancelled`, never a dangling `pending`. Idempotent and serialised with
    the completion path the same way as the booking branch."""
    result = await db.execute(
        select(UserPackagePurchase)
        .where(
            UserPackagePurchase.stripe_checkout_session_id == session_id,
            UserPackagePurchase.status == PurchaseStatus.pending,
        )
        .with_for_update()
    )
    purchase = result.scalar_one_or_none()
    if purchase is None:
        return False
    purchase.status = PurchaseStatus.cancelled
    return True


async def apply_checkout_expiry(db: AsyncSession, session: CheckoutSessionInfo) -> bool:
    """`checkout.session.expired` (B68): a pending purchase is cancelled, a
    pending booking hold takes the path the stub's cancel takes. A session
    paid meanwhile is already `completed` and matches neither."""
    if not session.id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="Checkout Session has no id"
        )
    if session.kind == CheckoutKind.booking.value:
        return await expire_pending_hold(db, session.id, clock.utcnow())
    if session.kind == CheckoutKind.package_purchase.value:
        return await cancel_pending_purchase(db, session.id)
    return False


def _required_uuid(raw: str | None, field: str) -> uuid.UUID:
    try:
        return uuid.UUID(str(raw))
    except (ValueError, AttributeError, TypeError):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Checkout Session metadata has no valid {field}",
        ) from None


async def _confirm_booking(
    db: AsyncSession,
    *,
    booking_id: uuid.UUID,
    org_id: uuid.UUID,
    session_id: str,
    locale: str,
    background_tasks: BackgroundTasks,
    email_gateway: EmailGateway,
    lock_gateway: LockGateway,
) -> bool:
    result = await db.execute(
        select(Booking)
        .options(selectinload(Booking.room).selectinload(Room.space), selectinload(Booking.user))
        .where(
            Booking.id == booking_id,
            Booking.org_id == org_id,
            Booking.stripe_checkout_session_id == session_id,
        )
        # Serialises concurrent deliveries of the same event: the second one
        # waits here, then re-reads the row as `confirmed` and is a no-op
        # instead of a second email and access code.
        .with_for_update(of=Booking)
        .execution_options(populate_existing=True)
    )
    booking = result.scalar_one_or_none()
    if booking is None:
        return False
    now = clock.utcnow()
    # Only an unpaid checkout hold can still be paid: `pending` with a
    # deadline, `expired` (always a lapsed hold), or a hold the customer let
    # go while it was still unpaid (`cancelled` with its deadline intact). A
    # paid booking has its deadline cleared on confirmation, so a duplicate
    # completion after a cancellation can never resurrect it.
    unpaid_hold = booking.hold_expires_at is not None or booking.status is BookingStatus.expired
    if not unpaid_hold or booking.status not in (
        BookingStatus.pending,
        BookingStatus.expired,
        BookingStatus.cancelled,
    ):
        # Already confirmed (duplicate delivery) or already resolved.
        return False

    # Money arrived for a hold that lapsed or was let go (C03 decision 7).
    # Re-entering the `confirmed` state makes the row count again for the
    # EXCLUDE constraint, which is what proves the slot is still free. If it
    # is not, keep the payment visible instead of dropping it: refunds are O02.
    # Expiry is lazy, so a hold can still read `pending` after its deadline
    # when nothing touched the slot since; treat that as late too.
    late = booking.status is not BookingStatus.pending or (
        booking.hold_expires_at is not None and booking.hold_expires_at <= now
    )
    if late:
        await expire_stale_holds(db, booking.room_id, booking.start_time, booking.end_time, now)
        # The bulk update above may have flipped this very row (lapsed but
        # still `pending`) and returned its pack share (C13); re-read what the
        # row is now, so the hours below move exactly once.
        await db.refresh(booking, attribute_names=["status"])
        previous = booking.status
        taken = await has_conflicting_booking(
            db,
            booking.room_id,
            booking.start_time,
            booking.end_time,
            exclude_booking_id=booking.id,
            now=now,
        )
        if not taken:
            # The EXCLUDE constraint is the last line against a concurrent
            # insert between the check above and this flush. A mixed hold also
            # needs its pack hours again: they went back when it lapsed, and
            # may have been spent since. Both live in the savepoint, so losing
            # the slot also undoes the re-debit.
            try:
                async with db.begin_nested():
                    fulfillable = await package_hours.settle_status_change(
                        db, booking, previous=previous, new=BookingStatus.confirmed, now=now
                    )
                    if fulfillable:
                        booking.status = BookingStatus.confirmed
                        booking.hold_expires_at = None
                        await db.flush()
            except DBAPIError as exc:
                if not is_lost_slot_race(exc):
                    raise
                taken = True
            else:
                taken = not fulfillable
        if taken:
            # Slot gone, or the pack can no longer pay its share: the money is
            # kept visible for a person to resolve, never dropped.
            await package_hours.settle_status_change(
                db, booking, previous=previous, new=BookingStatus.paid_unfulfilled, now=now
            )
            booking.status = BookingStatus.paid_unfulfilled
            booking.hold_expires_at = None
            # I01: the money arrived even though the slot is lost.
            if booking.paid_at is None:
                booking.paid_at = now
            await db.flush()
            return True
    else:
        booking.status = BookingStatus.confirmed
        booking.hold_expires_at = None
    # I01: the first completion is the moment the money was received; the
    # guards above already make a repeated webhook a no-op.
    if booking.paid_at is None:
        booking.paid_at = now

    email.enqueue_email(
        background_tasks,
        email_gateway,
        email.booking_confirmation_email(
            to=booking.user.email,
            space_name=booking.room.space.name,
            room_name=booking.room.name,
            start_time=booking.start_time,
            end_time=booking.end_time,
            location=email.space_location(booking.room.space),
            locale=locale,
        ),
    )

    # L01: the paid booking is confirmed — make sure the customer has their
    # one door PIN (the pass issues it on the lock). Best-effort: a lock
    # problem never fails an otherwise successfully-paid booking.
    await try_ensure_customer_access(
        db, user_id=booking.user_id, org_id=booking.org_id, space_id=booking.room.space_id
    )
    return True


async def _activate_purchase(
    db: AsyncSession, *, purchase_id: uuid.UUID, org_id: uuid.UUID, session_id: str
) -> bool:
    result = await db.execute(
        select(UserPackagePurchase).where(
            UserPackagePurchase.id == purchase_id,
            UserPackagePurchase.org_id == org_id,
            UserPackagePurchase.stripe_checkout_session_id == session_id,
        )
    )
    purchase = result.scalar_one_or_none()
    if purchase is None or purchase.status is not PurchaseStatus.pending:
        return False
    purchase.status = PurchaseStatus.active
    # I01: the money for the pack arrived now; `pending` above keeps a
    # repeated webhook from moving it.
    if purchase.paid_at is None:
        purchase.paid_at = clock.utcnow()
    return True


async def apply_checkout_completion(
    db: AsyncSession,
    session: CheckoutSessionInfo,
    *,
    background_tasks: BackgroundTasks,
    email_gateway: EmailGateway,
    lock_gateway: LockGateway,
) -> bool:
    # Async payment methods complete the session before the money lands.
    if session.payment_status != "paid":
        return False
    if session.kind not in (CheckoutKind.booking.value, CheckoutKind.package_purchase.value):
        return False
    if not session.id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Checkout Session has no id",
        )

    # org_id rides in the session metadata so the lookup stays tenant-scoped (§4).
    org_id = _required_uuid(session.org_id, "org_id")
    reference_id = _required_uuid(session.reference_id, "reference_id")

    if session.kind == CheckoutKind.booking.value:
        return await _confirm_booking(
            db,
            booking_id=reference_id,
            org_id=org_id,
            session_id=session.id,
            # No customer request here: the language the session was started
            # in comes back in its metadata (Portuguese when it has none).
            locale=normalize_locale(session.locale),
            background_tasks=background_tasks,
            email_gateway=email_gateway,
            lock_gateway=lock_gateway,
        )
    return await _activate_purchase(
        db, purchase_id=reference_id, org_id=org_id, session_id=session.id
    )


@router.post("/stripe")
async def stripe_webhook(
    request: Request,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
    gateway: PaymentGateway = Depends(get_payment_gateway),
    email_gateway: EmailGateway = Depends(get_email_gateway),
    lock_gateway: LockGateway = Depends(get_lock_gateway),
):
    """Payment provider event sink.

    Unauthenticated by design — the `Stripe-Signature` header verified against
    STRIPE_WEBHOOK_SECRET is the credential. An unverified payload is rejected
    with 400 before any query runs, so a forged event can never write.

    Returns a plain `{"received", "handled"}` ack rather than a wrapped
    resource: no client of ours reads it, the provider just needs a 2xx.
    """
    payload = await request.body()
    try:
        event = gateway.parse_webhook_event(payload, request.headers.get("stripe-signature"))
    except InvalidWebhookSignatureError:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid Stripe signature",
        ) from None
    except InvalidWebhookPayloadError:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Malformed webhook payload",
        ) from None

    if event.checkout_session is None:
        return {"received": True, "handled": False}
    if event.type == CHECKOUT_EXPIRED:
        return {
            "received": True,
            "handled": await apply_checkout_expiry(db, event.checkout_session),
        }
    if event.type != CHECKOUT_COMPLETED:
        return {"received": True, "handled": False}

    handled = await apply_checkout_completion(
        db,
        event.checkout_session,
        background_tasks=background_tasks,
        email_gateway=email_gateway,
        lock_gateway=lock_gateway,
    )
    return {"received": True, "handled": handled}
