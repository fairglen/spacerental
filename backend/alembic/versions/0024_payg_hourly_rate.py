"""One avulso hourly price per organisation (U05).

Revision ID: 0024_payg_hourly_rate
Revises: 0022_lock_events
Create Date: 2026-12-08

Until now the price of a pay-as-you-go ("avulso") hour was `rooms.hourly_rate`,
room by room. This adds the one price an admin edits next to the packs,
`organizations.payg_hourly_rate`, and seeds it so that **nothing changes on
deploy**:

- an organisation whose rooms all carry the same positive price gets that
  price;
- an organisation whose rooms carry different prices (or that has no room)
  is left NULL and goes on charging each room's own price, exactly as before,
  until an admin sets one price for all. The log names it.

`bookings.hourly_rate` freezes the price a booking was made at. Existing
rows take their room's price as it is today — what a cancellation credit
would be computed with if they were cancelled now — so a later price change
reprices none of them (K01: credit hours = amount paid / that price).

Expand-only (CLAUDE.md §6.5, E14): two nullable columns and a CHECK that NULL
satisfies; the previous release reads `rooms.hourly_rate`, which stays.
"""

import logging

import sqlalchemy as sa
from alembic import op

revision = "0024_payg_hourly_rate"
down_revision = "0022_lock_events"
branch_labels = None
depends_on = None

logger = logging.getLogger("alembic.runtime.migration")

SEED_ORG_PRICES = sa.text(
    """
    UPDATE organizations AS o
       SET payg_hourly_rate = r.rate
      FROM (
            SELECT org_id, min(hourly_rate) AS rate
              FROM rooms
             GROUP BY org_id
            HAVING count(DISTINCT hourly_rate) = 1 AND min(hourly_rate) > 0
           ) AS r
     WHERE o.id = r.org_id
       AND o.payg_hourly_rate IS NULL
    RETURNING o.slug, o.payg_hourly_rate
    """
)

# Organisations with rooms and still no price: their rooms disagree (or the
# one price they share is zero, which is not a price).
LEFT_PER_ROOM = sa.text(
    """
    SELECT o.slug, array_agg(DISTINCT r.hourly_rate ORDER BY r.hourly_rate) AS rates
      FROM organizations AS o
      JOIN rooms AS r ON r.org_id = o.id
     WHERE o.payg_hourly_rate IS NULL
     GROUP BY o.slug
     ORDER BY o.slug
    """
)

FREEZE_BOOKING_PRICES = sa.text(
    """
    UPDATE bookings AS b
       SET hourly_rate = r.hourly_rate
      FROM rooms AS r
     WHERE r.id = b.room_id
       AND b.hourly_rate IS NULL
    """
)


def seed_prices(connection) -> dict:
    """Fill the two new columns from what is charged today. Returns what it
    did (tests/test_pricing.py runs it on fixtures; the migration logs it)."""
    seeded = {row.slug: row.payg_hourly_rate for row in connection.execute(SEED_ORG_PRICES)}
    per_room = {row.slug: list(row.rates) for row in connection.execute(LEFT_PER_ROOM)}
    frozen = connection.execute(FREEZE_BOOKING_PRICES).rowcount
    return {"seeded": seeded, "per_room": per_room, "bookings": frozen}


def upgrade() -> None:
    op.add_column("organizations", sa.Column("payg_hourly_rate", sa.Numeric(10, 2), nullable=True))
    op.create_check_constraint(
        "ck_organizations_payg_hourly_rate_positive", "organizations", "payg_hourly_rate > 0"
    )
    op.add_column("bookings", sa.Column("hourly_rate", sa.Numeric(10, 2), nullable=True))

    outcome = seed_prices(op.get_bind())
    for slug, rate in outcome["seeded"].items():
        logger.info("0024: organisation %s — avulso price seeded at %s per hour", slug, rate)
    for slug, rates in outcome["per_room"].items():
        logger.warning(
            "0024: organisation %s — no avulso price seeded, its rooms cost %s per hour; "
            "each room keeps its own price until an admin sets one (Admin → Pacotes)",
            slug,
            ", ".join(str(rate) for rate in rates),
        )
    logger.info("0024: %s existing booking(s) keep their room's current price", outcome["bookings"])


def downgrade() -> None:
    op.drop_column("bookings", "hourly_rate")
    op.drop_constraint("ck_organizations_payg_hourly_rate_positive", "organizations", type_="check")
    op.drop_column("organizations", "payg_hourly_rate")
