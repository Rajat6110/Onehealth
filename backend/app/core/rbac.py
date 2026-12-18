"""Role-based access control: roles and their explicit permissions."""

PERMISSIONS: dict[str, str] = {
    "observations:read": "Read surveillance observations",
    "sources:read": "View data sources and ingestion history",
    "sources:manage": "Configure, sync and disable data sources",
    "ingestion:upload": "Upload and import files",
    "signals:read": "View detected signals",
    "signals:detect": "Run anomaly detection",
    "signals:review": "Dismiss or escalate signals",
    "investigations:read": "View investigations",
    "investigations:create": "Create investigations",
    "investigations:run_agents": "Run multi-agent investigations",
    "investigations:review": "Approve, reject or close investigations",
    "sampling:read": "View sampling plans",
    "sampling:optimize": "Run the sampling optimiser",
    "sampling:approve": "Approve or reject sampling plans",
    "research:read": "View experiments and models",
    "research:run": "Run experiments",
    "reports:read": "View reports",
    "reports:create": "Generate reports",
    "reports:approve": "Approve reports",
    "alerts:read": "View alerts",
    "alerts:manage": "Assign, annotate and dismiss alerts",
    "admin:users": "Manage users and memberships",
    "admin:settings": "Manage organisation settings",
    "audit:read": "Read the audit log",
}

_READ = [p for p in PERMISSIONS if p.endswith(":read") and p != "audit:read"]

ROLE_PERMISSIONS: dict[str, list[str]] = {
    "ADMIN": list(PERMISSIONS),
    "RESEARCHER": _READ + ["signals:detect", "investigations:create", "investigations:run_agents", "sampling:optimize",
                           "research:run", "reports:create", "ingestion:upload"],
    "SURVEILLANCE_ANALYST": _READ + ["sources:manage", "ingestion:upload", "signals:detect", "signals:review",
                                     "investigations:create", "investigations:run_agents", "sampling:optimize",
                                     "reports:create", "alerts:manage"],
    "REVIEWER": _READ + ["signals:review", "investigations:review", "sampling:approve", "reports:approve",
                         "alerts:manage", "audit:read"],
    "VIEWER": _READ,
}

ROLE_DESCRIPTIONS = {
    "ADMIN": "Full access including user and organisation management.",
    "RESEARCHER": "Runs experiments, investigations and sampling analyses.",
    "SURVEILLANCE_ANALYST": "Manages sources and ingestion, triages signals, runs investigations.",
    "REVIEWER": "Qualified reviewer who approves or rejects investigation outputs and sampling plans.",
    "VIEWER": "Read-only access.",
}
