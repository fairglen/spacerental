import uuid
from datetime import datetime
from enum import StrEnum
from typing import Annotated, Literal

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    EmailStr,
    Field,
    StringConstraints,
    computed_field,
    field_validator,
    model_validator,
)

from app.models.support import SupportCategory, SupportStatus
from app.schemas.booking import BookingOut
from app.schemas.bounds import _text

SupportMessage = _text(2000, min_length=20)


def short_reference(request_id: uuid.UUID) -> str:
    """What a person quotes in an email: "#3F9A12BC"."""
    return request_id.hex[:8].upper()


class SupportContext(BaseModel):
    """What the browser says about where the problem happened.

    A whitelist: anything else the client sends is dropped rather than stored,
    and each value is bounded, so this column can never become a dumping ground.
    """

    model_config = ConfigDict(extra="ignore")

    page_url: _text(2000) | None = None
    viewport: _text(50) | None = None
    user_agent: _text(500) | None = None
    app_version: _text(100) | None = None
    timestamp: _text(50) | None = None


class SupportRequestCreate(BaseModel):
    category: SupportCategory
    message: SupportMessage
    # Required for a visitor; ignored for a signed-in customer, whose address
    # comes from their account.
    contact_email: EmailStr | None = None
    booking_id: uuid.UUID | None = None
    context: SupportContext = SupportContext()
    # Honeypot. Hidden from people, irresistible to form-filling bots: a value
    # here means the request is answered like a success and thrown away.
    website: str = Field(default="", max_length=500)


class VisitDay(StrEnum):
    monday = "monday"
    tuesday = "tuesday"
    wednesday = "wednesday"
    thursday = "thursday"
    friday = "friday"
    saturday = "saturday"
    sunday = "sunday"


class VisitTime(StrEnum):
    """Part of the day, inside the hours the space is open (08:00 to 22:00)."""

    morning = "morning"  # 08:00 to 12:00
    afternoon = "afternoon"  # 12:00 to 18:00
    evening = "evening"  # 18:00 to 22:00


def _one_line(value: str) -> str:
    # These values go into an email subject and a one-line summary: a line
    # break or another control character has no business in a name.
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in value):
        raise ValueError("must not contain control characters")
    return value


def _line(max_length: int, min_length: int):
    return Annotated[
        str,
        StringConstraints(strip_whitespace=True, min_length=min_length, max_length=max_length),
        AfterValidator(_one_line),
    ]


def _phone(value: str) -> str:
    digits = sum(ch.isdigit() for ch in value)
    # E.164 allows 15 digits; six is the shortest number anyone can be called on.
    if not 6 <= digits <= 15:
        raise ValueError("must have between 6 and 15 digits")
    return value


VisitPhone = Annotated[
    str,
    StringConstraints(strip_whitespace=True, max_length=30, pattern=r"^\+?[0-9][0-9 ()./-]*$"),
    AfterValidator(_phone),
]


class VisitRequestCreate(BaseModel):
    """POST /support/visit-requests (U08): someone who wants to see the space
    before booking. Public, like the help form, and bounded the same way."""

    name: _line(120, min_length=2)
    email: EmailStr
    phone: VisitPhone
    profession: _line(120, min_length=2)
    preferred_days: list[VisitDay] = Field(default_factory=list, max_length=7)
    preferred_times: list[VisitTime] = Field(default_factory=list, max_length=3)
    message: _text(2000) = ""
    # The checkbox is required: anything but `true` is a 422.
    consent: Literal[True]
    # The language the page was shown in; the confirmation is written in it.
    locale: Literal["pt", "en"] = "pt"
    context: SupportContext = SupportContext()
    # Honeypot, as on the help form.
    website: str = Field(default="", max_length=500)

    @field_validator("preferred_days", "preferred_times")
    @classmethod
    def _each_once(cls, value: list) -> list:
        if len(set(value)) != len(value):
            raise ValueError("each option may be chosen once")
        return value

    @field_validator("message")
    @classmethod
    def _trimmed(cls, value: str) -> str:
        return value.strip()


class SupportRequestReceipt(BaseModel):
    """What the sender gets back. Deliberately NOT the message: a public
    endpoint never reflects attacker-supplied text."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    status: SupportStatus
    created_at: datetime

    @computed_field
    @property
    def reference(self) -> str:
        return short_reference(self.id)


class SupportRequestOut(BaseModel):
    """One inbox row for the operator (C19). Tenant-scoped by the router."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    category: SupportCategory
    status: SupportStatus
    contact_email: str
    user_id: uuid.UUID | None
    booking_id: uuid.UUID | None
    booking: BookingOut | None = None
    message: str
    context: dict
    created_at: datetime
    updated_at: datetime

    @computed_field
    @property
    def reference(self) -> str:
        return short_reference(self.id)


class SupportStatusUpdate(BaseModel):
    """PUT /admin/support/requests/{id} (C19, G04): status and/or the note."""

    status: SupportStatus | None = None
    admin_note: _text(2000) | None = None

    @model_validator(mode="after")
    def _something_to_do(self):
        if not self.model_fields_set:
            raise ValueError("nothing to change")
        return self


class SupportUserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str | None
    email: str


class SupportRequestDetailOut(SupportRequestOut):
    """The operator's full view (G04): plus the private note and the person."""

    admin_note: str | None = None
    user: SupportUserOut | None = None
