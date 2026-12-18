from sqlalchemy.orm import Session

from app.db.base import utcnow
from app.models import AuditLog


def audit(db: Session, *, action: str, user=None, organization_id=None, entity_type: str | None = None,
          entity_id=None, details: dict | None = None, ip: str | None = None) -> None:
    """Record a consequential operation. Caller commits."""
    db.add(AuditLog(created_at=utcnow(), organization_id=organization_id, user_id=getattr(user, "id", None), action=action,
                    entity_type=entity_type, entity_id=str(entity_id) if entity_id else None, details=details or {}, ip_address=ip))
