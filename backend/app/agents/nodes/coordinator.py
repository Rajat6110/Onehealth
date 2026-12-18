"""Investigation coordinator: builds context, registers trigger evidence and plans which agents run."""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta

from app.agents.nodes.base import AgentEnv
from app.agents.state.state import AgentOutput, Finding, InvestigationState

STREAM_AGENT = {"wastewater": "environmental", "environmental": "environmental", "clinical": "clinical", "animal": "animal_health", "genomic": "genomic"}
SPECIALIST_ORDER = ["environmental", "clinical", "animal_health", "genomic", "geospatial"]


def plan(env: AgentEnv, state: InvestigationState) -> AgentOutput:
    t = env.tools
    inv = env.investigation
    trigger = t.get_signal(state["triggering_signal_ids"][0]) if state.get("triggering_signal_ids") else None
    area = (trigger or {}).get("geographic_area_id") or inv.geographic_area_id
    end = (trigger or {}).get("window_end") or inv.time_end or datetime.now().astimezone()
    start = (trigger or {}).get("window_start") or inv.time_start or end - timedelta(weeks=8)
    neighbours = t.nearby_areas(area) if area else []
    pathogen = (trigger or {}).get("pathogen_id") or inv.pathogen_id
    scope = [area] + [n["id"] for n in neighbours] if area else []
    avail = t.data_availability(scope, end - timedelta(weeks=12), end + timedelta(days=7), [pathogen] if pathogen else None) if scope else {}
    findings = []
    code = None
    if trigger:
        src = t.source(uuid.UUID(trigger["source_id"])) if trigger.get("source_id") else None
        code = t.register_evidence(
            evidence_type="signal", source_label=f"Signal {trigger['code']} — ensemble detector v1.0", signal_id=trigger["id"],
            observation_ids=trigger["observation_ids"][-10:], source_id=src.id if src else None, source_url=src.homepage_url if src else None,
            observed_at=trigger["window_end"], area_id=area, classification="SUPPORTING" if (trigger.get("persistence_weeks") or 1) >= 2 else "CONTEXTUAL",
            dependency_group=f"{(src.dependency_group if src and src.dependency_group else 'src')}:{trigger['observation_type']}",
            is_synthetic=trigger["is_synthetic"],
            claim=(f"{trigger['observation_type'].title()} signal {trigger['code']}: robust z {trigger['score']:.1f}, observed {trigger['observed_value']} vs expected "
                   f"{trigger['baseline_value']}, elevated for {trigger.get('persistence_weeks')} week(s); detectors {', '.join(trigger['methods'])}."),
            payload={"max_recent_z": trigger["score"], "persistence": trigger.get("persistence_weeks"), "uncertainty": trigger.get("uncertainty")})
        findings.append(Finding(agent="coordinator", finding_type="observation", evidence_codes=[code],
                                statement=f"Investigation triggered by {trigger['observation_type']} signal {trigger['code']} in {t.area_name(area)}.",
                                metrics={"score": trigger["score"], "persistence": trigger.get("persistence_weeks")}))
    planned, rationale, skipped = [], [], []
    trig_stream = (trigger or {}).get("observation_type")
    for stream, agent in STREAM_AGENT.items():
        n = avail.get(stream, 0)
        if n > 0 or stream == trig_stream:
            if agent not in planned:
                planned.append(agent)
                rationale.append(f"{agent}: {n} {stream} observation(s) in scope")
        elif agent not in planned and not any(x["agent"] == agent for x in skipped):
            skipped.append({"agent": agent, "reason": f"no {stream} data in scope"})
    if env.excluded_streams:
        for stream in env.excluded_streams:
            agent = STREAM_AGENT.get(stream)
            if agent in planned and not any(STREAM_AGENT[s2] == agent and s2 not in env.excluded_streams and avail.get(s2) for s2 in STREAM_AGENT):
                planned.remove(agent)
                skipped.append({"agent": agent, "reason": f"{stream} source unavailable (robustness experiment)"})
    if area:
        planned.append("geospatial")
    if env.architecture == "B":
        # Single-agent baseline: no specialists; one analyst reasons over the trigger evidence only.
        skipped += [{"agent": a, "reason": "single-agent architecture"} for a in planned]
        planned = []
        rationale.append(f"geospatial: {len(neighbours)} neighbouring area(s) within 60 km")
    planned = [a for a in SPECIALIST_ORDER if a in planned]
    skipped = [s for s in skipped if s["agent"] not in planned]
    env.coordinator_updates = {
        "geographic_context": {"area_id": area, "area_name": t.area_name(area), "neighbours": neighbours,
                               "latitude": (trigger or {}).get("latitude"), "longitude": (trigger or {}).get("longitude")},
        "temporal_context": {"window_start": start.isoformat(), "window_end": end.isoformat()},
        "pathogen_context": {"pathogen_id": pathogen, "pathogen_name": t.pathogen_name(pathogen), "trigger": trigger and {**trigger, "observation_ids": None,
                                                                                                        "coordinate_precision": (trigger.get("uncertainty") or {}).get("geographic_uncertainty", {}).get("coordinate_precision")},
                             "trigger_evidence_code": code},
        "planned_agents": planned, "routing_rationale": rationale, "skipped_agents": skipped, "data_availability": avail,
        "is_synthetic": bool((trigger or {}).get("is_synthetic")),
    }
    return AgentOutput(agent="coordinator", findings=findings, data={"planned": planned},
                       missing_information=[] if trigger else [{"item": "Triggering signal", "importance": "high"}],
                       reasoning_summary=f"Planned {', '.join(planned)}; skipped {', '.join(s['agent'] for s in skipped) or 'none'} for lack of data.")
