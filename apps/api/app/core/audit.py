from typing import Any

from fastapi.encoders import jsonable_encoder
from sqlalchemy.orm import Session

from app.models.audit import AuditLog
from app.models.user import User


def log_action(
    db: Session,
    user: User,
    action: str,
    entity: str,
    entity_id: str | None = None,
    payload: dict[str, Any] | None = None,
) -> None:
    """Écrit une ligne d'audit dans la transaction courante (pas de commit)."""
    db.add(
        AuditLog(
            tenant_id=user.tenant_id,
            user_id=user.id,
            action=action,
            entity=entity,
            entity_id=entity_id,
            # UUID, date, Decimal… → types JSON (colonne JSONB)
            payload=jsonable_encoder(payload or {}),
        )
    )
