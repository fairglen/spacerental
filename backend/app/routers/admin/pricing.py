"""The avulso hourly price (U05): one price per organisation, next to the packs.

Admins read and write it, like the pack prices. Setting it also writes the
value to every room of the organisation in the same transaction: nothing in
this release reads the rooms' own column while the organisation has a price
(`Room.effective_hourly_rate` decides), but the release before U05 reads
nothing else, and a rolled-back deploy must keep charging what the operator
last set (CLAUDE.md §6.5, E14).

What already exists is never repriced: a booking keeps its `total_amount`
and the `hourly_rate` it was made at, a purchased pack its `amount_paid`.
"""

import logging
import uuid
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app import audit
from app.auth import require_admin
from app.config import settings
from app.database import get_db
from app.models.organization import Organization
from app.models.space import Room
from app.models.user import User
from app.schemas.pricing import PricingOut, PricingUpdate

logger = logging.getLogger(__name__)

router = APIRouter(tags=["admin"])


async def _pricing_out(db: AsyncSession, org: Organization) -> PricingOut:
    rates = (
        (
            await db.execute(
                select(Room.hourly_rate)
                .where(Room.org_id == org.id)
                .distinct()
                .order_by(Room.hourly_rate)
            )
        )
        .scalars()
        .all()
    )
    return PricingOut(
        hourly_rate=org.payg_hourly_rate,
        currency=settings.STRIPE_CURRENCY.upper(),
        room_rates=list(rates),
    )


def _audit_values(org: Organization, rate: Decimal | None) -> dict:
    return {"id": str(org.id), "payg_hourly_rate": None if rate is None else f"{rate:.2f}"}


@router.get("/pricing")
async def admin_get_pricing(
    org_id: uuid.UUID = Query(...),
    _: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    """The organisation's avulso price, or — while it has none — the prices
    its rooms carry."""
    org = await db.scalar(select(Organization).where(Organization.id == org_id))
    if org is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Organization not found")
    return {"pricing": await _pricing_out(db, org)}


@router.put("/pricing")
async def admin_update_pricing(
    body: PricingUpdate,
    org_id: uuid.UUID = Query(...),
    admin: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    """Set the price of one avulso hour for the whole organisation. It
    applies to bookings made from now on; nothing that exists is touched."""
    org = await db.scalar(select(Organization).where(Organization.id == org_id).with_for_update())
    if org is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Organization not found")
    before = _audit_values(org, org.payg_hourly_rate)
    changed = org.payg_hourly_rate != body.hourly_rate
    org.payg_hourly_rate = body.hourly_rate
    # The rooms' own copies, for the release that reads only them (see the
    # module docstring).
    await db.execute(
        update(Room)
        .where(Room.org_id == org_id, Room.hourly_rate != body.hourly_rate)
        .values(hourly_rate=body.hourly_rate)
        .execution_options(synchronize_session=False)
    )
    await db.flush()
    await db.refresh(org)
    # Saving the price already in force changes nothing worth a line in the
    # trail (the rooms' copies above are realigned either way).
    if changed:
        await audit.record(
            db,
            actor=admin,
            org_id=org_id,
            entity=org,
            action="pricing.update",
            before=before,
            after=_audit_values(org, org.payg_hourly_rate),
        )
    payload = {"pricing": await _pricing_out(db, org)}
    # Commit before responding: the admin screen refetches the rooms the
    # moment it has the answer, on another connection.
    await db.commit()
    return payload
