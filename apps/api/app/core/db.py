from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import settings

engine = create_engine(settings.DATABASE_URL, pool_pre_ping=True, future=True)
# Rôle sans contournement de la RLS (migration 0010)
APP_ROLE = "neurynex_app"

SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False, future=True)


@event.listens_for(Session, "before_flush")
def _fill_tenant_id(session: Session, _ctx, _instances) -> None:
    """Renseigne tenant_id sur les nouveaux objets à partir du tenant de la session.

    Les routers créent les objets sans tenant_id (ex. Medication(**payload)) ;
    tenant_db() / tenant_session() placent le tenant courant dans session.info.
    """
    tid = session.info.get("tenant_id")
    if not tid:
        return
    for obj in session.new:
        if hasattr(obj, "tenant_id") and obj.tenant_id is None:
            obj.tenant_id = tid


@event.listens_for(Session, "after_begin")
def _apply_tenant_context(session: Session, _transaction, connection) -> None:
    """À chaque transaction d'une session métier : tenant courant + rôle soumis à la RLS.

    set_config(..., true) et SET LOCAL ne durent qu'une transaction : sans ce hook,
    un db.commit() au milieu d'une requête faisait perdre le contexte du tenant.
    """
    tid = session.info.get("tenant_id")
    if not tid:
        return
    connection.execute(text("SELECT set_config('app.tenant_id', :tid, true)"), {"tid": str(tid)})
    connection.execute(text(f"SET LOCAL ROLE {APP_ROLE}"))


def get_db() -> Iterator[Session]:
    db: Session = SessionLocal()
    try:
        yield db
    finally:
        db.close()


@contextmanager
def tenant_session(tenant_id: str) -> Iterator[Session]:
    """Ouvre une session en fixant le tenant courant pour la RLS PostgreSQL."""
    db = SessionLocal()
    db.info["tenant_id"] = tenant_id  # appliqué par _apply_tenant_context
    try:
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()
