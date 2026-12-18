"""Shared, typed investigation state passed between LangGraph nodes."""
from __future__ import annotations

from typing import Any, Literal, TypedDict

from pydantic import BaseModel, Field

VerificationStatus = Literal["VERIFIED", "PARTIALLY_SUPPORTED", "CONTRADICTED", "INSUFFICIENT_EVIDENCE", "REQUIRES_HUMAN_REVIEW"]
FindingType = Literal["observation", "trend", "gap", "relation", "contradiction", "caution", "context"]


class Finding(BaseModel):
    """A deterministic statement derived from tool output. Every finding cites evidence codes."""

    agent: str
    finding_type: FindingType
    statement: str
    evidence_codes: list[str] = Field(min_length=1)
    metrics: dict[str, Any] = Field(default_factory=dict)
    direction: Literal["supports_activity", "against_activity", "neutral"] = "neutral"


class AgentOutput(BaseModel):
    agent: str
    findings: list[Finding] = Field(default_factory=list)
    missing_information: list[dict[str, Any]] = Field(default_factory=list)
    reasoning_summary: str
    data: dict[str, Any] = Field(default_factory=dict)


class HypothesisOut(BaseModel):
    code: str
    category: str
    title: str
    description: str
    status: Literal["SUPPORTED", "CONTRADICTED", "UNRESOLVED"]
    supporting_evidence_codes: list[str]
    contradicting_evidence_codes: list[str]
    missing_evidence: list[str]
    assessment: str
    support_score: float | None = None


class InvestigationState(TypedDict, total=False):
    investigation_id: str
    run_group: str
    triggering_signal_ids: list[str]
    geographic_context: dict[str, Any]
    temporal_context: dict[str, Any]
    pathogen_context: dict[str, Any]
    available_evidence: list[dict[str, Any]]
    competing_hypotheses: list[dict[str, Any]]
    identified_contradictions: list[dict[str, Any]]
    missing_information: list[dict[str, Any]]
    agent_findings: list[dict[str, Any]]
    sampling_recommendations: list[dict[str, Any]]
    verification_status: str
    requires_human_review: bool
    # orchestration bookkeeping
    planned_agents: list[str]
    completed_agents: list[str]
    failed_agents: list[str]
    skipped_agents: list[dict[str, str]]
    routing_rationale: list[str]
    data_availability: dict[str, int]
    follow_up_round: int
    fusion: dict[str, Any]
    verification: dict[str, Any]
    is_synthetic: bool
    errors: list[dict[str, Any]]
