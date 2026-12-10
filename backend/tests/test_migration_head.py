"""One Alembic head, and `alembic/HEAD` names it.

Two pull requests that each add a revision on the same parent merge without
a textual conflict and leave two heads; `alembic upgrade head` — what the
container entrypoint runs before the API starts — then refuses to run.
`backend/alembic/HEAD` is one line every migration PR has to change, so the
second of two such PRs conflicts there instead of merging silently. To
resolve it: re-point that PR's `down_revision` at the revision now on
`main`, and write the PR's own revision id in the file.
"""

from pathlib import Path

from alembic.config import Config
from alembic.script import ScriptDirectory

BACKEND = Path(__file__).resolve().parents[1]


def test_single_head_matches_pointer_file():
    config = Config(str(BACKEND / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND / "alembic"))
    heads = ScriptDirectory.from_config(config).get_heads()
    assert len(heads) == 1, f"expected one Alembic head, found {sorted(heads)}"
    pointer = (BACKEND / "alembic" / "HEAD").read_text().strip()
    assert pointer == heads[0], (
        f"backend/alembic/HEAD says {pointer!r} but the head is {heads[0]!r}: "
        "the PR that adds a revision updates the file"
    )
