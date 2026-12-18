"""Import every model so Alembic and ``Base.metadata`` see all tables."""
from app.models.identity import Organization, OrganizationMember, Permission, Role, User, role_permissions  # noqa: F401
from app.models.intelligence import AgentFinding, AgentRun, EvidenceItem, Hypothesis, Investigation, SignalDetection, SignalModel  # noqa: F401
from app.models.operations import (  # noqa: F401
    Alert,
    AuditLog,
    EvaluationResult,
    ModelRegistry,
    Report,
    ResearchExperiment,
    SamplingApproval,
    SamplingCandidate,
    SamplingPlan,
)
from app.models.reference import AnimalSpecies, GeographicArea, Pathogen, PathogenTaxonomy  # noqa: F401
from app.models.sources import DatasetVersion, DataSource, IngestionError, IngestionRun, SourceConfiguration  # noqa: F401
from app.models.surveillance import (  # noqa: F401
    AnimalHealthEvent,
    ClinicalAggregate,
    EnvironmentalSample,
    GenomicObservation,
    QualityAssessment,
    SurveillanceObservation,
    SurveillanceSite,
    WastewaterSample,
)
