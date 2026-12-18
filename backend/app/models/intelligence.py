"""Signals, investigations, hypotheses, evidence and agent runs."""
import uuid
from datetime import datetime

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Integer, String, Text
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, Timestamps, UUIDPk, utcnow


class SignalModel(UUIDPk, Timestamps, Base):
    __tablename__ = "signal_models"
    name: Mapped[str] = mapped_column(String(80))
    version: Mapped[str] = mapped_column(String(40))
    method: Mapped[str] = mapped_column(String(60))
    params: Mapped[dict] = mapped_column(JSONB, default=dict)
    description: Mapped[str] = mapped_column(Text, default="")


class SignalDetection(UUIDPk, Timestamps, Base):
    """Output of a statistical detector. Never written by an LLM."""

    __tablename__ = "signal_detections"
    code: Mapped[str] = mapped_column(String(40), unique=True)
    organization_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    signal_model_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("signal_models.id"))
    observation_type: Mapped[str] = mapped_column(String(30), index=True)
    pathogen_id: Mapped[str | None] = mapped_column(ForeignKey("pathogens.id"), nullable=True, index=True)
    geographic_area_id: Mapped[str | None] = mapped_column(ForeignKey("geographic_areas.id"), nullable=True, index=True)
    site_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("surveillance_sites.id"), nullable=True)
    source_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("data_sources.id"), nullable=True)
    series_key: Mapped[str] = mapped_column(String(300), index=True)
    detected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    window_start: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    window_end: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    observed_value: Mapped[float | None] = mapped_column(Float, nullable=True)
    baseline_value: Mapped[float | None] = mapped_column(Float, nullable=True)
    baseline_std: Mapped[float | None] = mapped_column(Float, nullable=True)
    score: Mapped[float] = mapped_column(Float)
    direction: Mapped[str] = mapped_column(String(10), default="up")
    methods_triggered: Mapped[list[str]] = mapped_column(ARRAY(String(40)), default=list)
    status: Mapped[str] = mapped_column(String(30), default="NEW", index=True)  # NEW | UNDER_REVIEW | DISMISSED | LINKED | REQUIRES_ATTENTION
    uncertainty: Mapped[dict] = mapped_column(JSONB, default=dict)  # component breakdown, never one number
    model_output: Mapped[dict] = mapped_column(JSONB, default=dict)  # raw detector scores per method
    observation_ids: Mapped[list[uuid.UUID]] = mapped_column(ARRAY(UUID(as_uuid=True)), default=list)
    is_synthetic: Mapped[bool] = mapped_column(Boolean, default=False)
    review_note: Mapped[str | None] = mapped_column(Text, nullable=True)


class Investigation(UUIDPk, Timestamps, Base):
    __tablename__ = "investigations"
    code: Mapped[str] = mapped_column(String(40), unique=True)
    organization_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    title: Mapped[str] = mapped_column(String(300))
    objective: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(40), default="INITIAL_TRIAGE", index=True)
    triggering_signal_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("signal_detections.id"), nullable=True)
    pathogen_id: Mapped[str | None] = mapped_column(ForeignKey("pathogens.id"), nullable=True)
    geographic_area_id: Mapped[str | None] = mapped_column(ForeignKey("geographic_areas.id"), nullable=True)
    time_start: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    time_end: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    verification_status: Mapped[str | None] = mapped_column(String(40), nullable=True)
    requires_human_review: Mapped[bool] = mapped_column(Boolean, default=True)
    reviewer_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=True)
    final_decision: Mapped[str | None] = mapped_column(String(60), nullable=True)
    summary: Mapped[dict] = mapped_column(JSONB, default=dict)
    state_snapshot: Mapped[dict] = mapped_column(JSONB, default=dict)
    model_versions: Mapped[dict] = mapped_column(JSONB, default=dict)
    history: Mapped[list] = mapped_column(JSONB, default=list)
    is_synthetic: Mapped[bool] = mapped_column(Boolean, default=False)
    created_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    hypotheses: Mapped[list["Hypothesis"]] = relationship(lazy="selectin", cascade="all, delete-orphan", order_by="Hypothesis.created_at")
    evidence: Mapped[list["EvidenceItem"]] = relationship(lazy="selectin", cascade="all, delete-orphan", order_by="EvidenceItem.created_at")


class EvidenceItem(UUIDPk, Timestamps, Base):
    __tablename__ = "evidence_items"
    code: Mapped[str] = mapped_column(String(40), index=True)  # EV-001 within an investigation
    investigation_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("investigations.id", ondelete="CASCADE"), index=True)
    evidence_type: Mapped[str] = mapped_column(String(40))  # observation | signal | statistical | report | context | coverage
    claim: Mapped[str] = mapped_column(Text)
    source_label: Mapped[str] = mapped_column(String(200))
    source_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("data_sources.id"), nullable=True)
    observation_ids: Mapped[list[uuid.UUID]] = mapped_column(ARRAY(UUID(as_uuid=True)), default=list)
    signal_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("signal_detections.id"), nullable=True)
    source_url: Mapped[str | None] = mapped_column(String(800), nullable=True)
    observed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    geographic_area_id: Mapped[str | None] = mapped_column(ForeignKey("geographic_areas.id"), nullable=True)
    quality_status: Mapped[str] = mapped_column(String(30), default="OK")
    classification: Mapped[str] = mapped_column(String(20), default="CONTEXTUAL")  # SUPPORTING | CONTRADICTING | CONTEXTUAL
    dependency_group: Mapped[str | None] = mapped_column(String(80), nullable=True)
    is_synthetic: Mapped[bool] = mapped_column(Boolean, default=False)
    payload: Mapped[dict] = mapped_column(JSONB, default=dict)
    produced_by: Mapped[str] = mapped_column(String(60), default="system")


class Hypothesis(UUIDPk, Timestamps, Base):
    __tablename__ = "hypotheses"
    investigation_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("investigations.id", ondelete="CASCADE"), index=True)
    code: Mapped[str] = mapped_column(String(20))
    title: Mapped[str] = mapped_column(String(300))
    description: Mapped[str] = mapped_column(Text)
    category: Mapped[str] = mapped_column(String(60))  # pathogen_activity | seasonal | reporting_artifact | sampling_change | instrument | population | environmental | testing_practice
    status: Mapped[str] = mapped_column(String(30), default="PROPOSED")
    supporting_evidence_codes: Mapped[list[str]] = mapped_column(ARRAY(String(40)), default=list)
    contradicting_evidence_codes: Mapped[list[str]] = mapped_column(ARRAY(String(40)), default=list)
    missing_evidence: Mapped[list] = mapped_column(JSONB, default=list)
    assessment: Mapped[str] = mapped_column(Text, default="")
    support_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    verification_status: Mapped[str | None] = mapped_column(String(40), nullable=True)
    proposed_by: Mapped[str] = mapped_column(String(60), default="epidemiology_agent")


class AgentRun(UUIDPk, Base):
    __tablename__ = "agent_runs"
    investigation_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("investigations.id", ondelete="CASCADE"), index=True)
    run_group: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), index=True)  # one graph execution
    agent_name: Mapped[str] = mapped_column(String(60), index=True)
    status: Mapped[str] = mapped_column(String(20))  # RUNNING | SUCCEEDED | FAILED | SKIPPED
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    provider: Mapped[str] = mapped_column(String(40), default="none")
    model: Mapped[str | None] = mapped_column(String(120), nullable=True)
    input_summary: Mapped[str] = mapped_column(Text, default="")
    input_evidence_codes: Mapped[list[str]] = mapped_column(ARRAY(String(40)), default=list)
    tool_calls: Mapped[list] = mapped_column(JSONB, default=list)
    output: Mapped[dict] = mapped_column(JSONB, default=dict)
    reasoning_summary: Mapped[str] = mapped_column(Text, default="")
    validation_status: Mapped[str] = mapped_column(String(30), default="PENDING")
    errors: Mapped[list] = mapped_column(JSONB, default=list)
    llm_calls: Mapped[int] = mapped_column(Integer, default=0)
    tokens: Mapped[int] = mapped_column(Integer, default=0)
    cost_usd: Mapped[float | None] = mapped_column(Float, nullable=True)


class AgentFinding(UUIDPk, Timestamps, Base):
    __tablename__ = "agent_findings"
    agent_run_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("agent_runs.id", ondelete="CASCADE"), index=True)
    investigation_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("investigations.id", ondelete="CASCADE"), index=True)
    agent_name: Mapped[str] = mapped_column(String(60))
    finding_type: Mapped[str] = mapped_column(String(40))  # observation | trend | gap | relation | contradiction | caution
    statement: Mapped[str] = mapped_column(Text)  # deterministic, built from tool output
    evidence_codes: Mapped[list[str]] = mapped_column(ARRAY(String(40)), default=list)
    metrics: Mapped[dict] = mapped_column(JSONB, default=dict)
    verification_status: Mapped[str] = mapped_column(String(40), default="UNVERIFIED")
    llm_summary: Mapped[str | None] = mapped_column(Text, nullable=True)  # generated text kept apart from the statement
