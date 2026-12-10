"""The pay-as-you-go ("avulso") hourly price of an organisation (U05)."""

from decimal import Decimal
from typing import Annotated

from pydantic import BaseModel, Field

# One hour, in the currency every charge is made in: strictly positive, two
# decimals at most — `Money` (schemas/bounds.py) with zero left out, because
# a free hour is not a price. Fits `organizations.payg_hourly_rate`,
# Numeric(10, 2).
PaygHourlyRate = Annotated[Decimal, Field(gt=0, max_digits=10, decimal_places=2)]


class PricingOut(BaseModel):
    """GET/PUT /admin/pricing. `hourly_rate` is the one price of an avulso
    hour, or null while the organisation has none; then `room_rates` — the
    distinct prices its rooms still carry, lowest first — is what is being
    charged, room by room."""

    hourly_rate: Decimal | None
    currency: str
    room_rates: list[Decimal]


class PricingUpdate(BaseModel):
    hourly_rate: PaygHourlyRate
