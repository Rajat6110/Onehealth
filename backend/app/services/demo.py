"""Load the synthetic demonstration scenario end to end (idempotent)."""
import logging

from sqlalchemy.orm import Session

from app.models import IngestionRun, Organization

log = logging.getLogger("sentinel.demo")


def load_demo(db: Session, org: Organization, run_agents: bool = True) -> dict:
    from app.services.sources import load_synthetic

    already = db.query(IngestionRun).filter(IngestionRun.organization_id == org.id, IngestionRun.trigger == "synthetic",
                                            IngestionRun.status == "SUCCEEDED").first()
    summary: dict = {}
    if already is None:
        summary["synthetic"] = {k: v for k, v in load_synthetic(db, org.id).items() if k != "ground_truth"}
    else:
        summary["synthetic"] = "already loaded"
    from app.services.detection import run_detection

    det = run_detection(db, org.id)
    summary["detection"] = {k: str(v) for k, v in det.items()}
    return summary
