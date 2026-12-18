"""Sampling plans, research experiments, alerts, reports and audit logs."""
import uuid
from datetime import datetime

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, Timestamps, UUIDPk


class SamplingPlan(UUIDPk, Timestamps, Base):
    __tablename__ = "sampling_plans"
    code: Mapped[str] = mapped_column(String(40), unique=True)
    organization_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    investigation_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("investigations.id", ondelete="SET NULL"), nullable=True, index=True)
    region_id: Mapped[str | None] = mapped_column(ForeignKey("geographic_areas.id"), nullable=True)
    pathogen_id: Mapped[str | None] = mapped_column(ForeignKey("pathogens.id"), nullable=True)
    method: Mapped[str] = mapped_column(String(40))  # greedy | ortools_cpsat
    budget: Mapped[float] = mapped_column(Float)
    max_sites: Mapped[int] = mapped_column(Integer)
    constraints: Mapped[dict] = mapped_column(JSONB, default=dict)
    status: Mapped[str] = mapped_column(String(30), default="PENDING_APPROVAL")  # PENDING_APPROVAL | APPROVED | REJECTED | SUPERSEDED
    total_cost: Mapped[float] = mapped_column(Float, default=0)
    total_information_gain: Mapped[float] = mapped_column(Float, default=0)
    coverage_before: Mapped[float | None] = mapped_column(Float, nullable=True)
    coverage_after: Mapped[float | None] = mapped_column(Float, nullable=True)
    diagnostics: Mapped[dict] = mapped_column(JSONB, default=dict)
    created_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=True)
    is_synthetic: Mapped[bool] = mapped_column(Boolean, default=False)
    candidates: Mapped[list["SamplingCandidate"]] = relationship(lazy="selectin", cascade="all, delete-orphan", order_by="SamplingCandidate.rank")


class SamplingCandidate(UUIDPk, Base):
    __tablename__ = "sampling_candidates"
    plan_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("sampling_plans.id", ondelete="CASCADE"), index=True)
    site_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("surveillance_sites.id"))
    rank: Mapped[int] = mapped_column(Integer)
    selected: Mapped[bool] = mapped_column(Boolean, default=False)
    expected_information_gain: Mapped[float] = mapped_column(Float)
    marginal_information_gain: Mapped[float] = mapped_column(Float, default=0)
    current_uncertainty: Mapped[float] = mapped_column(Float)
    cost: Mapped[float] = mapped_column(Float)
    coverage_gain: Mapped[float] = mapped_column(Float, default=0)
    existing_coverage: Mapped[float] = mapped_column(Float, default=0)
    reason: Mapped[str] = mapped_column(Text)
    limitations: Mapped[str] = mapped_column(Text, default="")


class SamplingApproval(UUIDPk, Timestamps, Base):
    __tablename__ = "sampling_approvals"
    plan_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("sampling_plans.id", ondelete="CASCADE"), index=True)
    reviewer_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"))
    decision: Mapped[str] = mapped_column(String(20))  # APPROVED | REJECTED
    note: Mapped[str] = mapped_column(Text, default="")


class ModelRegistry(UUIDPk, Timestamps, Base):
    __tablename__ = "model_registry"
    __table_args__ = (UniqueConstraint("name", "version"),)
    name: Mapped[str] = mapped_column(String(80))
    version: Mapped[str] = mapped_column(String(40))
    model_type: Mapped[str] = mapped_column(String(40))  # detector | forecaster | fusion | architecture
    params: Mapped[dict] = mapped_column(JSONB, default=dict)
    status: Mapped[str] = mapped_column(String(20), default="EXPERIMENTAL")  # EXPERIMENTAL | CANDIDATE | PRODUCTION | RETIRED
    description: Mapped[str] = mapped_column(Text, default="")


class ResearchExperiment(UUIDPk, Timestamps, Base):
    __tablename__ = "research_experiments"
    code: Mapped[str] = mapped_column(String(40), unique=True)
    organization_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(200))
    experiment_type: Mapped[str] = mapped_column(String(40))  # detection | architecture | forecasting | sampling
    config: Mapped[dict] = mapped_column(JSONB, default=dict)
    config_hash: Mapped[str] = mapped_column(String(64), index=True)
    benchmark_version: Mapped[str] = mapped_column(String(40))
    status: Mapped[str] = mapped_column(String(20), default="PENDING")
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=True)
    results: Mapped[list["EvaluationResult"]] = relationship(lazy="selectin", cascade="all, delete-orphan")


class EvaluationResult(UUIDPk, Timestamps, Base):
    __tablename__ = "evaluation_results"
    experiment_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("research_experiments.id", ondelete="CASCADE"), index=True)
    model_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("model_registry.id"), nullable=True)
    model_name: Mapped[str] = mapped_column(String(80))
    split: Mapped[str] = mapped_column(String(40))  # test | geo_holdout | ...
    metrics: Mapped[dict] = mapped_column(JSONB, default=dict)
    confusion: Mapped[dict] = mapped_column(JSONB, default=dict)
    extra: Mapped[dict] = mapped_column(JSONB, default=dict)


class Alert(UUIDPk, Timestamps, Base):
    __tablename__ = "alerts"
    organization_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    alert_type: Mapped[str] = mapped_column(String(40))  # new_signal | investigation_update | source_failure | quality_warning | pending_review | sampling_recommendation
    severity: Mapped[str] = mapped_column(String(20), default="info")  # info | warning | critical
    title: Mapped[str] = mapped_column(String(300))
    body: Mapped[str] = mapped_column(Text, default="")
    entity_type: Mapped[str | None] = mapped_column(String(40), nullable=True)
    entity_id: Mapped[str | None] = mapped_column(String(60), nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="NEW", index=True)  # NEW | READ | DISMISSED
    assigned_to: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=True)
    notes: Mapped[list] = mapped_column(JSONB, default=list)


class Report(UUIDPk, Timestamps, Base):
    __tablename__ = "reports"
    code: Mapped[str] = mapped_column(String(40), unique=True)
    organization_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    report_type: Mapped[str] = mapped_column(String(40))
    title: Mapped[str] = mapped_column(String(300))
    entity_id: Mapped[str | None] = mapped_column(String(60), nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="DRAFT")  # DRAFT | APPROVED
    content: Mapped[dict] = mapped_column(JSONB, default=dict)
    contains_ai_text: Mapped[bool] = mapped_column(Boolean, default=False)
    created_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=True)
    approved_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=True)
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class AuditLog(Base):
    __tablename__ = "audit_logs"
    id: Mapped[int] = mapped_column(primary_key=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    organization_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=True, index=True)
    user_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=True)
    action: Mapped[str] = mapped_column(String(80))
    entity_type: Mapped[str | None] = mapped_column(String(40), nullable=True)
    entity_id: Mapped[str | None] = mapped_column(String(60), nullable=True)
    details: Mapped[dict] = mapped_column(JSONB, default=dict)
    ip_address: Mapped[str | None] = mapped_column(String(64), nullable=True)
