"""What an installation of the old wall view left in the database.

The plugin no longer writes any of this: the old configuration document
(``local/wall.legacy.yaml``) and the tablet registry are only read - the
document once, to convert it, the registry by timers. Tests that need such
rows create them here, the way the old version stored them.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import select

from app.logic import repository
from app.model import database
from app.model.migration import LEGACY_DASHBOARD_ID, LEGACY_KIND, LEGACY_PATH, LEGACY_SOURCE
from app.model.models import Tablet, utcnow


def store_legacy(yaml_text: str, user: str = "operator") -> dict[str, Any]:
    """The old wall configuration as its document; a repeated call adds a revision."""
    return repository.upsert_document(
        LEGACY_SOURCE,
        LEGACY_PATH,
        kind=LEGACY_KIND,
        content=yaml_text,
        updated_by=user,
        dashboard_id=LEGACY_DASHBOARD_ID,
    )


def legacy_doc() -> dict[str, Any] | None:
    return repository.get_document(LEGACY_SOURCE, LEGACY_PATH)


def register_tablet(client_id: str, *, name: str = "", room: str | None = None) -> None:
    with database.get_session() as session:
        tablet = session.scalar(select(Tablet).where(Tablet.client_id == client_id))
        if tablet is None:
            tablet = Tablet(client_id=client_id, created_at=utcnow())
            session.add(tablet)
        tablet.name, tablet.room = name, room
        session.commit()


def unregister_tablet(client_id: str) -> None:
    with database.get_session() as session:
        session.delete(session.scalars(select(Tablet).where(Tablet.client_id == client_id)).one())
        session.commit()


def tablets() -> list[dict[str, Any]]:
    with database.get_session() as session:
        return [t.to_dict() for t in session.scalars(select(Tablet).order_by(Tablet.client_id))]
