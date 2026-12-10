"""Venue copy and room details (U04): the description in two languages, one
tag set and one capacity for every room, no air-conditioning or
soundproofing claim.

Revision ID: 0025_venue_copy_room_details
Revises: 0024_payg_hourly_rate
Create Date: 2026-12-08

Schema, expand-only (CLAUDE.md §6.5): `spaces.description_en`, nullable — the
previous release never reads it.

Data. The space's description and tags and the rooms' tags and capacity are
rows, not code, so the owner's copy change has to reach them here. It reaches
the venue this codebase's own bootstrap or seed created and nobody else's:
an organisation is "the venue" when it owns a room called Sala Calma, Sala
Brisa or Sala Névoa, or a space whose description is still one those two
wrote. For that organisation:

- the space's description becomes the new two-paragraph text, with its
  English twin in `description_en`, when it is one of the texts the bootstrap
  or the seed wrote — the bootstrap's is matched by how it begins, so the
  shortened edit production carries counts too. Any other text is the
  operator's own and stays;
- "Ar condicionado", "Isolamento acústico" and their variants leave the
  space's tags: the venue has neither;
- every room gets the same three tags and a capacity of 4 — the rooms are
  equipped alike — and a room description the seed wrote is refreshed.

Every change is printed with the value it replaced, so the deploy log keeps
the previous state: the downgrade drops the column and does not bring the old
texts back.
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import ARRAY, UUID

revision = "0025_venue_copy_room_details"
down_revision = "0024_payg_hourly_rate"
branch_labels = None
depends_on = None

# Copies on purpose, not imports from app/: a revision records what was
# written on the day it ran, whatever the application says later.
DESCRIPTION = (
    "Salas equipadas para profissionais de saúde e bem-estar. "
    "Reserve à hora e trabalhe à sua maneira.\n"
    "Um espaço partilhado onde cada profissional mantém a sua autonomia "
    "e a sua forma de trabalhar."
)
DESCRIPTION_EN = (
    "Fully equipped rooms for health and wellness professionals. "
    "Book by the hour and work your own way.\n"
    "A shared space where each professional keeps their autonomy "
    "and their own way of working."
)
ROOM_TAGS = ["Poltronas confortáveis", "Secretária", "Wi-Fi"]
ROOM_CAPACITY = 4
ROOM_DESCRIPTION = (
    "Sala equipada com poltronas confortáveis, secretária e Wi-Fi, para até 4 pessoas."
)

SITE_ROOM_NAMES = ("Sala Calma", "Sala Brisa", "Sala Névoa")
# How app.bootstrap's description began (E03), compared without case or
# spacing. Production's text was shortened by hand after that beginning.
BOOTSTRAP_DESCRIPTION_START = "gabinetes para profissionais de saúde e bem-estar, à hora"
# What app.seed wrote for the demo space, at one time or another.
SEED_SPACE_DESCRIPTIONS = (
    "Um espaço tranquilo para consultas e trabalho no coração de Lisboa.",
    "Um espaço tranquilo para consultas e trabalho, com salas privadas à hora.",
    (
        "Um espaço profissional partilhado para profissionais de saúde e bem-estar, "
        "com gabinetes à hora, conforto, privacidade e flexibilidade."
    ),
)
SEED_ROOM_DESCRIPTIONS = (
    "Gabinete tranquilo e acolhedor, preparado para consultas individuais.",
    "Gabinete mais amplo, com mesa de trabalho, preparado para consultas com tomada de notas.",
    "Gabinete luminoso, com luz natural, preparado para consultas individuais ou pequenos grupos.",
    *(f"Sala privada e confortável — {name}." for name in SITE_ROOM_NAMES),
)
# The claims that go, however they were typed.
REMOVED_CLAIMS = frozenset(
    {
        "ar condicionado",
        "ar-condicionado",
        "a/c",
        "ac",
        "climatização",
        "isolamento acústico",
        "isolamento acustico",
        "insonorizado",
        "insonorizada",
        "insonorização",
    }
)

spaces = sa.table(
    "spaces",
    sa.column("id", UUID(as_uuid=True)),
    sa.column("org_id", UUID(as_uuid=True)),
    sa.column("name", sa.String),
    sa.column("description", sa.Text),
    sa.column("description_en", sa.Text),
    sa.column("amenities", ARRAY(sa.Text)),
    sa.column("created_at", sa.DateTime(timezone=True)),
    sa.column("updated_at", sa.DateTime(timezone=True)),
)
rooms = sa.table(
    "rooms",
    sa.column("id", UUID(as_uuid=True)),
    sa.column("org_id", UUID(as_uuid=True)),
    sa.column("name", sa.String),
    sa.column("description", sa.Text),
    sa.column("capacity", sa.Integer),
    sa.column("amenities", ARRAY(sa.Text)),
    sa.column("created_at", sa.DateTime(timezone=True)),
    sa.column("updated_at", sa.DateTime(timezone=True)),
)


def _plain(text: str | None) -> str:
    return " ".join((text or "").split()).casefold()


_SEED_SPACE_PLAIN = frozenset(_plain(text) for text in SEED_SPACE_DESCRIPTIONS)
_SEED_ROOM_PLAIN = frozenset(_plain(text) for text in SEED_ROOM_DESCRIPTIONS)


def written_by_this_codebase(description: str | None) -> bool:
    """A space description the bootstrap or the seed wrote (see the module
    docstring), as opposed to one an operator typed."""
    plain = _plain(description)
    return plain.startswith(BOOTSTRAP_DESCRIPTION_START) or plain in _SEED_SPACE_PLAIN


def apply_venue_copy(connection) -> list[str]:
    """Rewrite the venue's rows and return what was printed, one line per
    row looked at. tests/test_venue_copy.py runs this on fixtures."""
    lines: list[str] = []

    def say(line: str) -> None:
        lines.append(line)
        print(f"0025: {line}")

    space_rows = connection.execute(
        sa.select(spaces).order_by(spaces.c.created_at, spaces.c.id)
    ).all()
    room_rows = connection.execute(sa.select(rooms).order_by(rooms.c.created_at, rooms.c.id)).all()
    if not space_rows and not room_rows:
        say("no spaces or rooms yet (a new database) — nothing to rewrite")
        return lines
    venue_orgs = {s.org_id for s in space_rows if written_by_this_codebase(s.description)} | {
        r.org_id for r in room_rows if r.name in SITE_ROOM_NAMES
    }
    if not venue_orgs:
        say(
            "no organisation owns a room called Sala Calma/Brisa/Névoa or a space with a "
            "description the bootstrap or the seed wrote — nothing changed; edit the "
            "description, tags and capacities in the admin area"
        )
        return lines

    for space in space_rows:
        if space.org_id not in venue_orgs:
            continue
        changes: dict[str, object] = {}
        if written_by_this_codebase(space.description):
            changes["description"] = DESCRIPTION
            changes["description_en"] = DESCRIPTION_EN
            say(
                f"space {space.name!r}: description {space.description!r} -> the new text, PT and EN"
            )
        elif space.description == DESCRIPTION and space.description_en is None:
            changes["description_en"] = DESCRIPTION_EN
            say(f"space {space.name!r}: description already the new text; English added")
        else:
            say(
                f"space {space.name!r}: description {space.description!r} is the operator's "
                "own — kept; change it in the admin area if it should follow the new copy"
            )
        current = list(space.amenities or [])
        kept = [tag for tag in current if _plain(tag) not in REMOVED_CLAIMS]
        if kept != current:
            changes["amenities"] = kept
            say(f"space {space.name!r}: tags {current} -> {kept}")
        if changes:
            connection.execute(
                spaces.update()
                .where(spaces.c.id == space.id)
                .values(**changes, updated_at=sa.func.now())
            )

    for room in room_rows:
        if room.org_id not in venue_orgs:
            continue
        changes = {}
        current = list(room.amenities or [])
        if current != ROOM_TAGS:
            changes["amenities"] = ROOM_TAGS
        if room.capacity != ROOM_CAPACITY:
            changes["capacity"] = ROOM_CAPACITY
        if _plain(room.description) in _SEED_ROOM_PLAIN:
            changes["description"] = ROOM_DESCRIPTION
        if not changes:
            say(f"room {room.name!r}: already as it should be")
            continue
        say(
            f"room {room.name!r}: tags {current} -> {ROOM_TAGS}, "
            f"capacity {room.capacity} -> {ROOM_CAPACITY}"
            + (f", description {room.description!r} refreshed" if "description" in changes else "")
        )
        connection.execute(
            rooms.update().where(rooms.c.id == room.id).values(**changes, updated_at=sa.func.now())
        )
    return lines


def upgrade() -> None:
    op.add_column("spaces", sa.Column("description_en", sa.Text(), nullable=True))
    apply_venue_copy(op.get_bind())


def downgrade() -> None:
    # The rows keep their new texts, tags and capacities: what they replaced
    # is in the upgrade's output, not in the database.
    op.drop_column("spaces", "description_en")
