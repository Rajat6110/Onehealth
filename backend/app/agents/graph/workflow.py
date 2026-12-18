"""LangGraph wiring of the investigation workflow with conditional routing.

coordinator → [environmental | clinical | animal_health | genomic | geospatial]* (only the planned ones, in order)
            → epidemiology → (sampling, if registered candidates exist) → verification
            → (one follow-up round if evidence is insufficient and an unplanned specialist has data)
            → finalize (human review gate) → END
Specialists run sequentially because they share one database session; each failure is isolated.
"""
from __future__ import annotations

from langgraph.graph import END, START, StateGraph

from app.agents.nodes import specialists
from app.agents.nodes.base import AgentEnv, execute
from app.agents.nodes.coordinator import SPECIALIST_ORDER, plan
from app.agents.nodes.epidemiology import epidemiology
from app.agents.nodes.sampling_agent import sampling
from app.agents.nodes.verification import verify
from app.agents.state.state import InvestigationState

SPECIALISTS = {"environmental": specialists.environmental, "clinical": specialists.clinical, "animal_health": specialists.animal_health,
               "genomic": specialists.genomic, "geospatial": specialists.geospatial}


def build_graph(env: AgentEnv, finalize):
    g = StateGraph(InvestigationState)

    def coordinator_node(state):
        env.coordinator_updates = {}
        up = execute(env, "coordinator", state, plan, input_summary="triggering signal + data availability")
        up.update(env.coordinator_updates)
        return up

    def make_specialist(name):
        def node(state):
            return execute(env, name, state, SPECIALISTS[name], input_summary=f"area {state['geographic_context'].get('area_id')}")
        return node

    def epidemiology_node(state):
        env.invest_updates = {}
        up = execute(env, "epidemiology", state, epidemiology, input_summary="all specialist findings")
        up.update(env.invest_updates)
        return up

    def sampling_node(state):
        env.sampling_recs = []
        up = execute(env, "sampling", state, sampling, input_summary="region + uncertainty")
        up["sampling_recommendations"] = env.sampling_recs
        return up

    def verification_node(state):
        env.verification_result = {}
        up = execute(env, "verification", state, verify, input_summary="all findings, evidence and hypotheses")
        vr = env.verification_result or {"overall": "REQUIRES_HUMAN_REVIEW", "issues": [{"type": "verification_failed"}]}
        up.update({"verification": vr, "verification_status": vr["overall"], "requires_human_review": True})
        return up

    def follow_up_node(state):
        # Trigger follow-up retrieval: add an unplanned specialist once when evidence is insufficient.
        extra = [a for a in SPECIALIST_ORDER if a not in state.get("planned_agents", []) and a not in state.get("completed_agents", [])]
        add = extra[:1]
        return {"planned_agents": state.get("planned_agents", []) + add, "follow_up_round": state.get("follow_up_round", 0) + 1,
                "routing_rationale": state.get("routing_rationale", []) + [f"follow-up: added {', '.join(add) or 'nothing'} after insufficient evidence"]}

    g.add_node("coordinator", coordinator_node)
    for name in SPECIALISTS:
        g.add_node(name, make_specialist(name))
    g.add_node("epidemiology", epidemiology_node)
    g.add_node("sampling", sampling_node)
    g.add_node("verification", verification_node)
    g.add_node("follow_up", follow_up_node)
    g.add_node("finalize", lambda state: finalize(state))

    def next_specialist(state):
        done = set(state.get("completed_agents", [])) | set(state.get("failed_agents", []))
        for a in state.get("planned_agents", []):
            if a in SPECIALISTS and a not in done:
                return a
        return "epidemiology"

    def after_epidemiology(state):
        from app.models import SurveillanceSite

        if env.architecture in ("B", "C"):
            return "finalize"  # no verification or adaptive sampling in these baselines
        g_ctx = state.get("geographic_context", {})
        region = [g_ctx.get("area_id")] + [n["id"] for n in g_ctx.get("neighbours", [])]
        has_candidates = env.db.query(SurveillanceSite.id).filter(SurveillanceSite.organization_id == env.investigation.organization_id,
                                                                  SurveillanceSite.is_candidate.is_(True),
                                                                  SurveillanceSite.geographic_area_id.in_(region)).first() is not None
        h1 = next((h for h in state.get("competing_hypotheses", []) if h["code"] == "H1"), None)
        if has_candidates and (h1 is None or h1["status"] != "CONTRADICTED"):
            return "sampling"
        return "verification"

    def after_verification(state):
        if state.get("verification_status") == "INSUFFICIENT_EVIDENCE" and state.get("follow_up_round", 0) == 0:
            unplanned = [a for a in SPECIALIST_ORDER if a not in state.get("planned_agents", [])
                         and (state.get("data_availability", {}).get({"environmental": "environmental", "clinical": "clinical",
                                                                      "animal_health": "animal", "genomic": "genomic"}.get(a, ""), 0) > 0)]
            if unplanned:
                return "follow_up"
        return "finalize"

    routes = list(SPECIALISTS) + ["epidemiology"]
    g.add_edge(START, "coordinator")
    g.add_conditional_edges("coordinator", next_specialist, routes)
    for name in SPECIALISTS:
        g.add_conditional_edges(name, next_specialist, routes)
    g.add_conditional_edges("epidemiology", after_epidemiology, ["sampling", "verification", "finalize"])
    g.add_edge("sampling", "verification")
    g.add_conditional_edges("verification", after_verification, ["follow_up", "finalize"])
    g.add_conditional_edges("follow_up", next_specialist, routes)
    g.add_edge("finalize", END)
    return g.compile()


def graph_definition() -> dict:
    """Static description of the workflow for the operations-center diagram."""
    nodes = ["coordinator", *SPECIALISTS, "epidemiology", "sampling", "verification", "follow_up", "finalize"]
    edges = [("START", "coordinator")] + [("coordinator", s) for s in SPECIALISTS] + [(s, "epidemiology") for s in SPECIALISTS] + \
            [("epidemiology", "sampling"), ("epidemiology", "verification"), ("sampling", "verification"), ("verification", "follow_up"),
             ("follow_up", "geospatial"), ("verification", "finalize"), ("finalize", "human_review")]
    return {"nodes": nodes + ["human_review"], "edges": [{"from": a, "to": b, "conditional": a in ("coordinator", "epidemiology", "verification", "follow_up") or a in SPECIALISTS}
                                                          for a, b in edges]}
