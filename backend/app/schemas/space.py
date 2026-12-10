import uuid
from datetime import datetime, time
from decimal import Decimal
from typing import Literal

from pydantic import AliasChoices, BaseModel, ConfigDict, Field, field_validator, model_validator

from app.media import public_url
from app.schemas.bounds import (
    Address,
    Capacity,
    City,
    Color,
    Description,
    ImageUrls,
    Latitude,
    Longitude,
    Money,
    Name,
    PostalCode,
    RejectExplicitNull,
    Tags,
    TimeZoneName,
    Weekday,
)


class AvailabilityRuleOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    room_id: uuid.UUID
    day_of_week: int
    open_time: time
    close_time: time
    is_active: bool


class AvailabilityRuleIn(BaseModel):
    day_of_week: Weekday
    open_time: time
    close_time: time

    @field_validator("open_time", "close_time")
    @classmethod
    def _require_hour_aligned_time(cls, value: time) -> time:
        if value.minute or value.second or value.microsecond:
            raise ValueError("must be on the hour")
        return value

    @model_validator(mode="after")
    def _require_opening_before_closing(self):
        if self.open_time >= self.close_time:
            raise ValueError("open_time must be before close_time")
        return self


class AvailabilityRulesSetBody(BaseModel):
    rules: list[AvailabilityRuleIn] = Field(max_length=50)


# Why a slot is not bookable (H01), so the calendar can style each case on
# its own: a gone-by hour, someone's booking, operator blocked time, or an hour
# past the customer's horizon. `None` exactly when `available` is true.
SlotReason = Literal["past", "booked", "blocked", "beyond_window"]


class AvailabilitySlot(BaseModel):
    start: datetime
    end: datetime
    available: bool
    reason: SlotReason | None = None


class PhotoOut(BaseModel):
    """One photo as clients see it: always absolute URLs, never storage keys."""

    id: str
    url: str
    thumb_url: str
    # Unknown for a photo carried over from an external `images` URL.
    width: int | None = None
    height: int | None = None

    @model_validator(mode="before")
    @classmethod
    def _resolve_stored_keys(cls, data):
        if isinstance(data, dict) and "key" in data:
            return {
                **data,
                "url": public_url(data["key"]),
                "thumb_url": public_url(data["thumb_key"]),
            }
        return data


class PhotoOrder(BaseModel):
    # The full list, in the order wanted; the first becomes the cover.
    order: list[uuid.UUID] = Field(max_length=50)


class OpeningHoursOut(BaseModel):
    """One open window of a room's week as the public sees it (V06): weekday
    0 = Monday, times in UTC like every rule (R01). Never the rule's id."""

    model_config = ConfigDict(from_attributes=True)

    day_of_week: int
    open_time: time
    close_time: time


# U05: the price a room payload carries is the one a booking is charged at —
# `Room.effective_hourly_rate` (the organisation's avulso price when it has
# one, the room's own otherwise). The name on the wire stays `hourly_rate`;
# a plain dict (a test, a snapshot read back) is still accepted by that name.
_EFFECTIVE_RATE = AliasChoices("effective_hourly_rate", "hourly_rate")


class RoomOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    space_id: uuid.UUID
    org_id: uuid.UUID
    name: str
    description: str | None
    capacity: int
    hourly_rate: Decimal = Field(validation_alias=_EFFECTIVE_RATE)
    images: list[str]
    photos: list[PhotoOut] = []
    amenities: list[str]
    color: str
    is_active: bool
    created_at: datetime
    updated_at: datetime
    # The room's active opening windows, when the route loaded them (the
    # public space detail does): what "Onde estamos" derives the hours from.
    availability_rules: list[OpeningHoursOut] = []

    @field_validator("availability_rules", mode="before")
    @classmethod
    def _active_only(cls, rules):
        return [r for r in rules if getattr(r, "is_active", True)]


class RoomSummary(BaseModel):
    """What a booking row carries about its room (P2.2): the name and the
    price — what every list shows — instead of the whole `RoomOut` with four
    photos and seven opening windows per row (≈2.3 KB each). No photo: no
    list renders one, and a cover with two URLs was 290 bytes a row. The
    single-booking routes keep `RoomOut`."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    space_id: uuid.UUID
    name: str
    hourly_rate: Decimal = Field(validation_alias=_EFFECTIVE_RATE)


class RoomCreate(BaseModel):
    name: Name
    description: Description | None = None
    capacity: Capacity = 1
    # U05: required only while the organisation has no avulso price; once it
    # has one the room takes it, and a different value here is refused.
    hourly_rate: Money | None = None
    color: Color = "#6366f1"
    amenities: Tags = []
    images: ImageUrls = []


class RoomUpdate(RejectExplicitNull):
    nullable_fields = frozenset({"description"})

    name: Name | None = None
    description: Description | None = None
    capacity: Capacity | None = None
    hourly_rate: Money | None = None
    color: Color | None = None
    amenities: Tags | None = None
    images: ImageUrls | None = None
    is_active: bool | None = None


def _coordinates_come_together(latitude: Decimal | None, longitude: Decimal | None) -> None:
    if (latitude is None) != (longitude is None):
        raise ValueError("latitude and longitude must be given together, or both left empty")


class SpaceOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    org_id: uuid.UUID
    name: str
    description: str | None
    # The description in English (U04); null = show `description`.
    description_en: str | None = None
    address: str | None
    city: str | None
    postal_code: str | None
    latitude: Decimal | None
    longitude: Decimal | None
    # The clock every room's opening hours are read on (R01).
    timezone: str
    images: list[str]
    photos: list[PhotoOut] = []
    amenities: list[str]
    is_active: bool
    created_at: datetime
    updated_at: datetime
    rooms: list[RoomOut] | None = None


class SpaceCreate(BaseModel):
    name: Name
    description: Description | None = None
    description_en: Description | None = None
    address: Address | None = None
    city: City | None = None
    postal_code: PostalCode | None = None
    latitude: Latitude | None = None
    longitude: Longitude | None = None
    # The clock the rooms' opening hours are read on (R01); Lisbon for the pilot.
    timezone: TimeZoneName = "Europe/Lisbon"
    images: ImageUrls = []
    amenities: Tags = []

    @model_validator(mode="after")
    def _require_both_coordinates(self):
        _coordinates_come_together(self.latitude, self.longitude)
        return self


class CopyToAllDaysBody(BaseModel):
    """POST /admin/rooms/{id}/availability/copy-to-all-days (G04): the weekday
    whose window(s) every other day gets."""

    day_of_week: Weekday


class SpaceUpdate(RejectExplicitNull):
    nullable_fields = frozenset(
        {
            "description",
            "description_en",
            "address",
            "city",
            "postal_code",
            "latitude",
            "longitude",
        }
    )

    name: Name | None = None
    description: Description | None = None
    description_en: Description | None = None
    address: Address | None = None
    city: City | None = None
    postal_code: PostalCode | None = None
    latitude: Latitude | None = None
    longitude: Longitude | None = None
    timezone: TimeZoneName | None = None
    images: ImageUrls | None = None
    amenities: Tags | None = None
    is_active: bool | None = None

    @model_validator(mode="after")
    def _require_both_coordinates(self):
        # Omitted means "leave as is", so one coordinate alone would be judged
        # against a stored value this body cannot see. A point is one value:
        # it is sent whole, set or cleared, or not at all.
        sent = self.model_fields_set & {"latitude", "longitude"}
        if len(sent) == 1:
            raise ValueError("latitude and longitude must be sent together")
        _coordinates_come_together(self.latitude, self.longitude)
        return self
