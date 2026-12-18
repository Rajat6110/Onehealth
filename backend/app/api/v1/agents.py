from fastapi import APIRouter, Depends
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.agents.graph.workflow import graph_definition
from app.agents.llm.providers import LLMClient
from app.agents.nodes.base import AGENT_LABELS
from app.api.deps import Context, Page, paginate, pagination, require
from app.api.v1.investigations import run_dict
from app.core.errors import NotFound
from app.db.session import get_db
from app.models import AgentRun, Investigation

router = APIRouter(prefix="/agents", tags=["agents"])


@router.get("")
def overview(ctx: Context = Depends(require("investigations:read")), db: Session = Depends(get_db)):
    base = db.query(AgentRun).join(Investigation, Investigation.id == AgentRun.investigation_id).filter(Investigation.organization_id == ctx.organization_id)
    rows = base.with_entities(AgentRun.agent_name, AgentRun.status, func.count(), func.avg(func.extract("epoch", AgentRun.finished_at - AgentRun.started_at)),
                              func.sum(AgentRun.llm_calls), func.sum(AgentRun.tokens)).group_by(AgentRun.agent_name, AgentRun.status).all()
    stats: dict = {}
    for name, status, n, avg_s, calls, tokens in rows:
        s = stats.setdefault(name, {"agent": name, "label": AGENT_LABELS.get(name, name), "runs": 0, "succeeded": 0, "failed": 0, "running": 0,
                                    "avg_ms": None, "llm_calls": 0, "tokens": 0})
        s["runs"] += n
        s[{"SUCCEEDED": "succeeded", "FAILED": "failed"}.get(status, "running")] += n
        if avg_s is not None and status == "SUCCEEDED":
            s["avg_ms"] = round(float(avg_s) * 1000, 1)
        s["llm_calls"] += int(calls or 0)
        s["tokens"] += int(tokens or 0)
    tool_rows = base.with_entities(AgentRun.tool_calls).all()
    tools: dict = {}
    for (calls,) in tool_rows:
        for c in calls or []:
            tools[c["tool"]] = tools.get(c["tool"], 0) + 1
    llm = LLMClient()
    prov, model = llm.label
    return {"agents": [stats.get(k, {"agent": k, "label": v, "runs": 0, "succeeded": 0, "failed": 0, "running": 0, "avg_ms": None, "llm_calls": 0, "tokens": 0})
                       for k, v in AGENT_LABELS.items()],
            "tool_usage": dict(sorted(tools.items(), key=lambda kv: -kv[1])), "llm_provider": prov, "llm_model": model,
            "llm_note": "offline = deterministic template summaries built from structured findings; configure GEMINI_API_KEY or OPENROUTER_API_KEY to use a model." if prov == "offline" else None,
            "graph": graph_definition()}


@router.get("/runs")
def runs(ctx: Context = Depends(require("investigations:read")), page: Page = Depends(pagination), status: str | None = None,
         agent: str | None = None, investigation_id: str | None = None, db: Session = Depends(get_db)):
    q = db.query(AgentRun).join(Investigation, Investigation.id == AgentRun.investigation_id).filter(Investigation.organization_id == ctx.organization_id)
    if status:
        q = q.filter(AgentRun.status == status)
    if agent:
        q = q.filter(AgentRun.agent_name == agent)
    if investigation_id:
        q = q.filter(AgentRun.investigation_id == investigation_id)
    codes = dict(db.query(Investigation.id, Investigation.code).filter_by(organization_id=ctx.organization_id))
    return paginate(q.order_by(AgentRun.started_at.desc()), page, lambda r: run_dict(r) | {"investigation_code": codes.get(r.investigation_id)})


@router.get("/runs/{run_id}")
def run_detail(run_id: str, ctx: Context = Depends(require("investigations:read")), db: Session = Depends(get_db)):
    r = db.query(AgentRun).join(Investigation, Investigation.id == AgentRun.investigation_id).filter(
        Investigation.organization_id == ctx.organization_id, AgentRun.id == run_id).one_or_none()
    if r is None:
        raise NotFound("Agent run")
    inv = db.get(Investigation, r.investigation_id)
    return run_dict(r, with_detail=True) | {"investigation_code": inv.code}
