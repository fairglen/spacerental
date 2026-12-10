import decimal
import uuid
from datetime import datetime, time

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    Time,
    func,
    select,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, UUID
from sqlalchemy.orm import Mapped, column_property, mapped_column, relationship

from app.database import Base
from app.models.organization import Organization


class Space(Base):
    __tablename__ = "spaces"
    # The API refuses these too (schemas/space.py); the constraints cover the
    # writers that never pass through it: the seed, psql, a future import.
    __table_args__ = (
        CheckConstraint(
            "(latitude IS NULL) = (longitude IS NULL)", name="ck_spaces_coordinates_together"
        ),
        CheckConstraint("latitude BETWEEN -90 AND 90", name="ck_spaces_latitude_range"),
        CheckConstraint("longitude BETWEEN -180 AND 180", name="ck_spaces_longitude_range"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        server_default=func.uuid_generate_v4(),
    )
    org_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    # The same text in English (U04), shown when the customer reads the app
    # in English; NULL falls back to `description`.
    description_en: Mapped[str | None] = mapped_column(Text, nullable=True)
    address: Mapped[str | None] = mapped_column(Text, nullable=True)
    city: Mapped[str | None] = mapped_column(String(100), nullable=True)
    postal_code: Mapped[str | None] = mapped_column(String(20), nullable=True)
    # The location's own clock (R01): an IANA zone name. Every AvailabilityRule
    # of every room here is read on this clock — 08:00 means 08:00 on the
    # door, summer and winter — while bookings and slots stay UTC instants.
    timezone: Mapped[str] = mapped_column(
        String(64), nullable=False, default="Europe/Lisbon", server_default="Europe/Lisbon"
    )
    # Six decimal places is about 11 cm, and what a maps app hands out.
    latitude: Mapped[decimal.Decimal | None] = mapped_column(Numeric(9, 6), nullable=True)
    longitude: Mapped[decimal.Decimal | None] = mapped_column(Numeric(9, 6), nullable=True)
    images: Mapped[list[str]] = mapped_column(
        ARRAY(Text), nullable=False, default=list, server_default="{}"
    )
    amenities: Mapped[list[str]] = mapped_column(
        ARRAY(Text), nullable=False, default=list, server_default="{}"
    )
    # Uploaded photos, in display order; the first is the cover (C14). Each is
    # `{id, key, thumb_key, width, height}` for a file we store, or
    # `{id, url, thumb_url, width, height}` for an external URL carried over
    # from `images`. Replaced as a whole list on every change, never mutated in
    # place: JSONB columns do not see in-place edits.
    photos: Mapped[list[dict]] = mapped_column(
        JSONB, nullable=False, default=list, server_default="[]"
    )
    is_active: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default="true"
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )

    organization: Mapped["Organization"] = relationship(
        "Organization", back_populates="spaces", lazy="noload"
    )
    # passive_deletes: the FK's ON DELETE CASCADE removes the rooms when a
    # space is hard-deleted (G02); without it the ORM would try to null out
    # `rooms.space_id` first, which is NOT NULL.
    rooms: Mapped[list["Room"]] = relationship(
        "Room",
        back_populates="space",
        lazy="noload",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )


class Room(Base):
    __tablename__ = "rooms"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        server_default=func.uuid_generate_v4(),
    )
    space_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("spaces.id", ondelete="CASCADE"), nullable=False
    )
    org_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    capacity: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default="1")
    # The room's own price. Since U05 it is what an hour costs only while the
    # organisation has no avulso price (`organizations.payg_hourly_rate` is
    # NULL); once that is set every room's copy is kept equal to it, for the
    # release before U05, which reads nothing else (CLAUDE.md §6.5, E14).
    hourly_rate: Mapped[decimal.Decimal] = mapped_column(Numeric(10, 2), nullable=False)
    # U05: what an hour in this room costs right now — the organisation's
    # avulso price when it has one, the room's own rate otherwise. The one
    # place that decides it: every charge and every payload reads THIS
    # (`RoomOut.hourly_rate` is filled from it), so no screen can show a
    # price the booking is not charged at. Loaded with the row, like a column.
    effective_hourly_rate: Mapped[decimal.Decimal] = column_property(
        func.coalesce(
            select(Organization.payg_hourly_rate)
            .where(Organization.id == org_id)
            .correlate_except(Organization)
            .scalar_subquery(),
            hourly_rate,
        )
    )
    images: Mapped[list[str]] = mapped_column(
        ARRAY(Text), nullable=False, default=list, server_default="{}"
    )
    amenities: Mapped[list[str]] = mapped_column(
        ARRAY(Text), nullable=False, default=list, server_default="{}"
    )
    # Uploaded photos, in display order; the first is the cover (C14). Each is
    # `{id, key, thumb_key, width, height}` for a file we store, or
    # `{id, url, thumb_url, width, height}` for an external URL carried over
    # from `images`. Replaced as a whole list on every change, never mutated in
    # place: JSONB columns do not see in-place edits.
    photos: Mapped[list[dict]] = mapped_column(
        JSONB, nullable=False, default=list, server_default="[]"
    )
    color: Mapped[str] = mapped_column(
        String(20), nullable=False, default="#6366f1", server_default="#6366f1"
    )
    is_active: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default="true"
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )

    space: Mapped["Space"] = relationship("Space", back_populates="rooms", lazy="noload")
    organization: Mapped["Organization"] = relationship("Organization", lazy="noload")
    availability_rules: Mapped[list["AvailabilityRule"]] = relationship(
        "AvailabilityRule", back_populates="room", lazy="noload", passive_deletes=True
    )
    bookings: Mapped[list["Booking"]] = relationship(  # noqa: F821
        "Booking", back_populates="room", lazy="noload", passive_deletes=True
    )


class AvailabilityRule(Base):
    __tablename__ = "availability_rules"
    __table_args__ = (Index("ix_availability_rules_room_id_day", "room_id", "day_of_week"),)

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        server_default=func.uuid_generate_v4(),
    )
    room_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("rooms.id", ondelete="CASCADE"), nullable=False
    )
    day_of_week: Mapped[int] = mapped_column(Integer, nullable=False)
    open_time: Mapped[time] = mapped_column(Time, nullable=False, server_default="09:00:00")
    close_time: Mapped[time] = mapped_column(Time, nullable=False, server_default="20:00:00")
    is_active: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default="true"
    )

    room: Mapped["Room"] = relationship("Room", back_populates="availability_rules", lazy="noload")
