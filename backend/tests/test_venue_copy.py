"""U04: the venue's copy and room details.

Two things are proven here: what migration 0025 does to the rows that already
exist (and to whose rows), and that a space's English description travels
through the admin and public API.
"""

import importlib.util
from decimal import Decimal
from pathlib import Path

import pytest
from app.models.organization import Organization, OrgPlan
from app.models.space import Room, Space
from app.site_facts import (
    ROOM_AMENITIES,
    ROOM_CAPACITY,
    VENUE_AMENITIES,
    VENUE_DESCRIPTION,
    VENUE_DESCRIPTION_EN,
)
from sqlalchemy import select

API = "/api/v1"
MIGRATION = (
    Path(__file__).parent.parent / "alembic" / "versions" / "0025_venue_copy_room_details.py"
)
# What production's space says today: the bootstrap's text, shortened by hand.
PRODUCTION_DESCRIPTION = (
    "Gabinetes para profissionais de saúde e bem-estar, à hora, em Massamá — Queluz. "
    "Reserve online e pague só as horas que usa."
)
# What app.bootstrap wrote until U04 (E03).
BOOTSTRAP_ROOMS = {
    "Sala Calma": (2, ["Ar condicionado", "Isolamento acústico", "Wi-Fi", "2 cadeirões"]),
    "Sala Brisa": (2, ["Ar condicionado", "Isolamento acústico", "Mesa de trabalho", "Wi-Fi"]),
    "Sala Névoa": (6, ["Ar condicionado", "Luz natural", "4–6 lugares", "Wi-Fi"]),  # noqa: RUF001
}


def migration():
    spec = importlib.util.spec_from_file_location("migration_0025", MIGRATION)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


async def _org(db_session, slug: str) -> Organization:
    org = Organization(name=slug, slug=slug, plan=OrgPlan.starter, settings={})
    db_session.add(org)
    await db_session.flush()
    return org


async def _space(db_session, org, *, name, description, amenities) -> Space:
    space = Space(org_id=org.id, name=name, description=description, images=[], amenities=amenities)
    db_session.add(space)
    await db_session.flush()
    return space


async def _room(db_session, space, *, name, capacity, amenities, description=None) -> Room:
    room = Room(
        space_id=space.id,
        org_id=space.org_id,
        name=name,
        description=description,
        capacity=capacity,
        hourly_rate=Decimal("12.00"),
        color="#A8D5BA",
        amenities=amenities,
        images=[],
    )
    db_session.add(room)
    await db_session.flush()
    return room


async def _production_like_venue(db_session) -> Space:
    org = await _org(db_session, "flowspace")
    space = await _space(
        db_session,
        org,
        name="FlowSpace",
        description=PRODUCTION_DESCRIPTION,
        amenities=["Ar condicionado", "Wi-Fi"],
    )
    for name, (capacity, amenities) in BOOTSTRAP_ROOMS.items():
        await _room(db_session, space, name=name, capacity=capacity, amenities=amenities)
    return space


async def _run(db_session) -> list[str]:
    await db_session.commit()
    connection = await db_session.connection()
    lines = await connection.run_sync(migration().apply_venue_copy)
    await db_session.commit()
    db_session.expire_all()
    return lines


@pytest.mark.asyncio
class TestMigration0025:
    async def test_the_production_venue_gets_the_new_copy_tags_and_capacity(self, db_session):
        space = await _production_like_venue(db_session)
        price_before = Decimal("12.00")

        await _run(db_session)

        await db_session.refresh(space)
        assert space.description == VENUE_DESCRIPTION
        assert space.description_en == VENUE_DESCRIPTION_EN
        assert "\n" in space.description  # two paragraphs, the break kept
        assert space.amenities == list(VENUE_AMENITIES)
        rooms = (await db_session.execute(select(Room))).scalars().all()
        assert {r.name for r in rooms} == set(BOOTSTRAP_ROOMS)
        for room in rooms:
            assert room.amenities == list(ROOM_AMENITIES)
            assert room.capacity == ROOM_CAPACITY
            # Tags and capacity only: a migration about copy never reprices.
            assert room.hourly_rate == price_before

    async def test_the_bootstraps_own_text_is_recognised_whatever_followed_its_beginning(
        self, db_session
    ):
        org = await _org(db_session, "flowspace")
        space = await _space(
            db_session,
            org,
            name="FlowSpace",
            description=(
                "Gabinetes para profissionais de saúde e bem-estar, à hora, em Queluz — Massamã. "
                "Sem contratos nem caução: reserve online e pague só as horas que usa."
            ),
            amenities=["Wi-Fi"],
        )
        await _run(db_session)
        await db_session.refresh(space)
        assert (space.description, space.description_en) == (
            VENUE_DESCRIPTION,
            VENUE_DESCRIPTION_EN,
        )

    async def test_an_operators_own_description_is_kept_and_said_so(self, db_session):
        space = await _production_like_venue(db_session)
        space.description = "O nosso espaço em Queluz, com três salas para terapia."
        lines = await _run(db_session)

        await db_session.refresh(space)
        assert space.description == "O nosso espaço em Queluz, com três salas para terapia."
        assert space.description_en is None
        assert any("operator's own" in line for line in lines)
        # The rooms still mark the organisation as the venue: the claim goes
        # from the space's tags and the rooms are brought in line.
        assert space.amenities == ["Wi-Fi"]
        rooms = (await db_session.execute(select(Room))).scalars().all()
        assert all(r.amenities == list(ROOM_AMENITIES) for r in rooms)

    async def test_another_organisations_rows_are_not_touched(self, db_session):
        """Tenant scoping (CLAUDE.md §4): the copy change is the venue's, so
        an operator whose rooms really have air conditioning keeps the tag."""
        await _production_like_venue(db_session)
        other = await _org(db_session, "outro-espaco")
        other_space = await _space(
            db_session,
            other,
            name="Outro Espaço",
            description="Gabinetes no centro de Lisboa.",
            amenities=["Ar condicionado", "Wi-Fi"],
        )
        other_room = await _room(
            db_session,
            other_space,
            name="Sala 1",
            capacity=2,
            amenities=["Ar condicionado", "Insonorizado"],
        )

        await _run(db_session)

        await db_session.refresh(other_space)
        await db_session.refresh(other_room)
        assert other_space.description == "Gabinetes no centro de Lisboa."
        assert other_space.description_en is None
        assert other_space.amenities == ["Ar condicionado", "Wi-Fi"]
        assert (other_room.capacity, other_room.amenities) == (
            2,
            ["Ar condicionado", "Insonorizado"],
        )

    async def test_a_second_run_changes_nothing(self, db_session):
        space = await _production_like_venue(db_session)
        await _run(db_session)
        await db_session.refresh(space)
        stamp = space.updated_at
        room_stamps = {
            r.id: r.updated_at for r in (await db_session.execute(select(Room))).scalars()
        }

        lines = await _run(db_session)

        await db_session.refresh(space)
        assert space.updated_at == stamp
        for room in (await db_session.execute(select(Room))).scalars():
            assert room.updated_at == room_stamps[room.id]
        assert all("->" not in line for line in lines)

    async def test_a_new_database_has_nothing_to_rewrite(self, db_session):
        lines = await _run(db_session)
        assert lines == ["no spaces or rooms yet (a new database) — nothing to rewrite"]

    async def test_a_database_without_the_venue_is_left_alone_and_says_so(self, db_session):
        org = await _org(db_session, "outro-espaco")
        space = await _space(
            db_session, org, name="Outro", description=None, amenities=["Ar condicionado"]
        )
        lines = await _run(db_session)
        await db_session.refresh(space)
        assert space.amenities == ["Ar condicionado"]
        assert len(lines) == 1
        assert "nothing changed" in lines[0]


@pytest.mark.asyncio
class TestEnglishDescription:
    async def test_an_admin_sets_it_and_the_public_detail_serves_it(
        self, client, admin_headers, test_org
    ):
        created = await client.post(
            f"{API}/admin/spaces",
            params={"org_id": str(test_org.id)},
            headers=admin_headers,
            json={
                "name": "FlowSpace",
                "description": VENUE_DESCRIPTION,
                "description_en": VENUE_DESCRIPTION_EN,
            },
        )
        assert created.status_code == 201, created.text
        space = created.json()["space"]
        assert space["description_en"] == VENUE_DESCRIPTION_EN

        public = await client.get(f"{API}/spaces/{space['id']}")
        assert public.status_code == 200
        assert public.json()["space"]["description"] == VENUE_DESCRIPTION
        assert public.json()["space"]["description_en"] == VENUE_DESCRIPTION_EN
        listed = (await client.get(f"{API}/spaces")).json()["spaces"]
        assert [s["description_en"] for s in listed] == [VENUE_DESCRIPTION_EN]

    async def test_it_is_optional_and_an_explicit_null_clears_it(
        self, client, admin_headers, test_org, test_space
    ):
        params = {"org_id": str(test_org.id)}
        assert (await client.get(f"{API}/spaces/{test_space.id}")).json()["space"][
            "description_en"
        ] is None

        updated = await client.put(
            f"{API}/admin/spaces/{test_space.id}",
            params=params,
            headers=admin_headers,
            json={"description_en": "A calm place."},
        )
        assert updated.status_code == 200, updated.text
        assert updated.json()["space"]["description_en"] == "A calm place."

        cleared = await client.put(
            f"{API}/admin/spaces/{test_space.id}",
            params=params,
            headers=admin_headers,
            json={"description_en": None},
        )
        assert cleared.status_code == 200, cleared.text
        assert cleared.json()["space"]["description_en"] is None

    async def test_it_is_bounded_like_the_portuguese_one(
        self, client, admin_headers, test_org, test_space
    ):
        resp = await client.put(
            f"{API}/admin/spaces/{test_space.id}",
            params={"org_id": str(test_org.id)},
            headers=admin_headers,
            json={"description_en": "x" * 5001},
        )
        assert resp.status_code == 422

    async def test_a_customer_cannot_set_it(
        self, client, auth_headers, test_member, test_org, test_space
    ):
        resp = await client.put(
            f"{API}/admin/spaces/{test_space.id}",
            params={"org_id": str(test_org.id)},
            headers=auth_headers,
            json={"description_en": "Mine now."},
        )
        assert resp.status_code == 403
