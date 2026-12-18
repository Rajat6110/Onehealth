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
    if run_agents:
        from app.investigations.service import create_from_signal, run_investigation
        from app.models import Investigation, SignalDetection

        if not db.query(Investigation).filter_by(organization_id=org.id).first():
            # Investigate the strongest persistent synthetic signal and the one-week environmental spike.
            sigs = db.query(SignalDetection).filter_by(organization_id=org.id).order_by(SignalDetection.score.desc()).all()
            picks = []
            persistent = [s for s in sigs if (s.model_output or {}).get("persistence_weeks", 1) >= 2 and s.observation_type == "wastewater"]
            transient = [s for s in sigs if (s.model_output or {}).get("persistence_weeks", 1) == 1 and s.observation_type == "environmental"]
            picks += persistent[:1] + transient[:1]
            summary["investigations"] = []
            for sig in picks:
                inv = create_from_signal(db, org.id, str(sig.id))
                db.commit()
                inv = run_investigation(db, inv)
                summary["investigations"].append({"code": inv.code, "status": inv.status, "verification": inv.verification_status})
    return summary
