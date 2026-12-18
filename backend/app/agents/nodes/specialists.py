"""Specialist agents. Each one uses only its own tools and returns structured findings with evidence codes."""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta

from app.agents.nodes.base import AgentEnv
from app.agents.state.state import AgentOutput, Finding, InvestigationState


def _claim(env: AgentEnv, code: str) -> str:
    from app.models import EvidenceItem

    return env.db.query(EvidenceItem.claim).filter_by(investigation_id=env.investigation.id, code=code).scalar()


def _ctx(state: InvestigationState):
    g, t, p = state["geographic_context"], state["temporal_context"], state["pathogen_context"]
    end = datetime.fromisoformat(t["window_end"])
    return g["area_id"], [n["id"] for n in g.get("neighbours", [])], end, p.get("pathogen_id")


def _group(env: AgentEnv, source_ids: list[str], stream: str) -> str:
    for sid in source_ids:

        s = env.tools.source(uuid.UUID(sid))
        if s and s.dependency_group:
            return f"{s.dependency_group}:{stream}"
    return f"source:{(source_ids or ['unknown'])[0]}:{stream}"


def _stream_evidence(env: AgentEnv, stats: dict, label: str, area_name: str, stream: str) -> tuple[str, str]:
    """Register a statistical evidence item for one series and return (code, classification)."""
    z = stats.get("max_recent_z")
    pers = stats.get("persistence", 0)
    ratio = stats.get("ratio_to_expected")
    if z is not None and z >= 3.5 and pers >= 2:
        cls = "SUPPORTING"
        claim = f"{label} in {area_name} exceeded its seasonal expectation for {pers} consecutive week(s) (max robust z {z}, latest {ratio}x expected)."
    elif z is not None and z >= 3.5:
        cls = "CONTEXTUAL"
        claim = f"{label} in {area_name} showed a single-week excursion (robust z {z}) that did not persist."
    else:
        cls = "CONTRADICTING"
        claim = f"{label} in {area_name} stayed within its seasonal expectation over the last 6 weeks (max robust z {z})."
    src = stats.get("source_ids", [])

    code = env.tools.register_evidence(
        evidence_type="statistical", claim=claim, source_label=f"{label} — seasonal-adjusted detector v1.0",
        observation_ids=stats.get("observation_ids", [])[-8:], source_id=uuid.UUID(src[0]) if src else None, area_id=stats.get("area_id"),
        classification=cls, dependency_group=_group(env, src, stream), is_synthetic=stats.get("is_synthetic", False),
        quality_status="REVIEW" if stats.get("missing_weeks_recent") else "OK",
        payload={k: stats.get(k) for k in ("max_recent_z", "persistence", "ratio_to_expected", "recent_values", "recent_expected", "recent_z",
                                           "unit", "missing_weeks_recent", "year_over_year_ratio", "quality_flags")})
    return code, cls


def environmental(env: AgentEnv, state: InvestigationState) -> AgentOutput:
    area, neighbours, end, pathogen = _ctx(state)
    t = env.tools
    findings, missing = [], []
    trigger = state["pathogen_context"].get("trigger") or {}
    for stream, label in (("wastewater", "Wastewater concentration"), ("environmental", "Environmental sample concentration")):
        for a in [area] + neighbours:
            site = trigger.get("site_id") if (a == area and trigger.get("observation_type") == stream) else None
            st = t.series_stats(stream, a, pathogen, end, site_id=site)
            if not st.get("available"):
                if a == area:
                    missing.append({"item": f"No {stream} data for {t.area_name(a)}", "importance": "high" if stream == "wastewater" else "medium"})
                continue
            code, cls = _stream_evidence(env, st, label, t.area_name(a), stream)
            if a != area and cls == "CONTRADICTING":
                continue  # quiet neighbours are recorded as evidence but not narrated
            findings.append(Finding(agent="environmental", finding_type="trend" if cls != "CONTRADICTING" else "observation",
                                    statement=_claim(env, code),
                                    evidence_codes=[code], metrics={"area": a, "stream": stream, "z": st.get("max_recent_z"),
                                                                     "persistence": st.get("persistence"), "classification": cls,
                                                                     "missing_weeks": st.get("missing_weeks_recent")},
                                    direction={"SUPPORTING": "supports_activity", "CONTRADICTING": "against_activity"}.get(cls, "neutral")))
            if st.get("missing_weeks_recent"):
                findings.append(Finding(agent="environmental", finding_type="gap", evidence_codes=[code],
                                        statement=f"{st['missing_weeks_recent']} of the last 6 weekly {stream} reports from {t.area_name(a)} are missing.",
                                        metrics={"area": a, "stream": stream, "missing_weeks": st["missing_weeks_recent"]}))
    if trigger.get("observation_type") in ("wastewater", "environmental"):
        peers = t.peer_sites_same_type(trigger.get("site_id"), trigger["observation_type"], pathogen, end)
        if peers:
            agree = [p for p in peers if (p.get("max_recent_z") or 0) >= 3.5 and (p.get("persistence") or 0) >= 1]
            code = t.register_evidence(evidence_type="statistical", claim=f"{len(agree)} of {len(peers)} nearby {trigger['observation_type']} sites of the same type show elevated values in the same weeks.",
                                       source_label="Peer-site comparison", observation_ids=[i for p in peers for i in p["observation_ids"]][:12],
                                       area_id=area, classification="SUPPORTING" if agree else "CONTRADICTING",
                                       dependency_group=f"peer:{trigger['observation_type']}", is_synthetic=state.get("is_synthetic", False),
                                       payload={"peers": peers})
            findings.append(Finding(agent="environmental", finding_type="relation", evidence_codes=[code],
                                    statement=f"Peer comparison: {len(agree)}/{len(peers)} same-type sites within 60 km are also elevated.",
                                    metrics={"peers_elevated": len(agree), "peers_total": len(peers)},
                                    direction="supports_activity" if agree else "against_activity"))
    rp = t.reporting_pattern("wastewater", area, end)
    if rp.get("available") and rp["reports_per_week_early"] and rp["reports_per_week_late"] > 1.5 * rp["reports_per_week_early"]:
        code = t.register_evidence(evidence_type="statistical", claim=f"Wastewater sampling frequency in {t.area_name(area)} rose from {rp['reports_per_week_early']} to {rp['reports_per_week_late']} reports/week.",
                                   source_label="Reporting-pattern analysis", observation_ids=rp["observation_ids"], area_id=area,
                                   classification="CONTEXTUAL", dependency_group="reporting:wastewater", payload=rp)
        findings.append(Finding(agent="environmental", finding_type="caution", evidence_codes=[code],
                                statement="Sampling frequency increased during the window; part of the change may reflect sampling intensity.",
                                metrics=rp))
    return AgentOutput(agent="environmental", findings=findings, missing_information=missing,
                       reasoning_summary=f"Compared wastewater and environmental series for {t.area_name(area)} and {len(neighbours)} neighbouring area(s) "
                                         "against seasonal baselines; checked peer sites and sampling frequency.")


def clinical(env: AgentEnv, state: InvestigationState) -> AgentOutput:
    area, neighbours, end, pathogen = _ctx(state)
    t = env.tools
    findings, missing = [], []
    from app.models import EvidenceItem

    for a in [area] + neighbours:
        st = t.series_stats("clinical", a, pathogen, end)
        if not st.get("available"):
            if a == area:
                missing.append({"item": f"No aggregated clinical data for {t.area_name(a)}", "importance": "high"})
            continue
        code, cls = _stream_evidence(env, st, "Aggregated clinical case counts", t.area_name(a), "clinical")
        if a != area and cls == "CONTRADICTING":
            continue
        claim = env.db.query(EvidenceItem.claim).filter_by(investigation_id=env.investigation.id, code=code).scalar()
        findings.append(Finding(agent="clinical", finding_type="trend" if cls != "CONTRADICTING" else "observation", statement=claim,
                                evidence_codes=[code], metrics={"area": a, "z": st.get("max_recent_z"), "persistence": st.get("persistence"), "classification": cls},
                                direction={"SUPPORTING": "supports_activity", "CONTRADICTING": "against_activity"}.get(cls, "neutral")))
        if a == area:
            rp = t.reporting_pattern("clinical", a, end)
            if rp.get("available"):
                tv = rp.get("test_volume_ratio_recent_vs_baseline")
                pb, pr = rp.get("positivity_baseline"), rp.get("positivity_recent")
                testing_change = bool(tv and tv > 1.4 and pb and pr and pr <= pb * 1.15)
                code2 = t.register_evidence(
                    evidence_type="statistical", source_label="Clinical reporting-pattern analysis", observation_ids=rp["observation_ids"], area_id=a,
                    claim=(f"Clinical test volume changed {tv}x versus baseline; positivity {pb} → {pr}; median reporting delay {rp.get('median_delay_days')} days."
                           if tv else f"Median clinical reporting delay {rp.get('median_delay_days')} days; {rp['gaps_over_10_days']} reporting gap(s) over 10 days."),
                    classification="CONTRADICTING" if testing_change else "CONTEXTUAL", dependency_group="reporting:clinical", payload=rp,
                    is_synthetic=st.get("is_synthetic", False))
                findings.append(Finding(agent="clinical", finding_type="caution" if testing_change else "context", evidence_codes=[code2],
                                        statement=("Testing volume rose while positivity stayed flat, consistent with a testing-practice change."
                                                   if testing_change else "No testing-volume change large enough to explain the clinical pattern."),
                                        metrics={"test_volume_ratio": tv, "positivity_baseline": pb, "positivity_recent": pr,
                                                 "median_delay_days": rp.get("median_delay_days"), "testing_change": testing_change,
                                                 "gaps": rp["gaps_over_10_days"]}))
                if (rp.get("median_delay_days") or 0) >= 10:
                    findings.append(Finding(agent="clinical", finding_type="caution", evidence_codes=[code2],
                                            statement=f"Clinical reports arrive with a median delay of {rp['median_delay_days']} days; recent weeks are likely incomplete.",
                                            metrics={"median_delay_days": rp["median_delay_days"]}))
                    missing.append({"item": f"Most recent clinical weeks for {t.area_name(a)} (reporting delay)", "importance": "medium"})
    return AgentOutput(agent="clinical", findings=findings, missing_information=missing,
                       reasoning_summary="Compared aggregated case counts with seasonal baselines and checked test volume, positivity and reporting delay. No patient-level data used.")


def animal_health(env: AgentEnv, state: InvestigationState) -> AgentOutput:
    area, neighbours, end, pathogen = _ctx(state)
    t = env.tools
    ev = t.animal_events([area] + neighbours, end)
    findings, missing = [], []
    if not ev.get("available"):
        missing.append({"item": "No animal-health reports for the area or its neighbours", "importance": "medium"})
        return AgentOutput(agent="animal_health", findings=[], missing_information=missing, reasoning_summary="No animal-health reports in scope.")
    for a in [area] + neighbours:
        st = t.series_stats("animal", a, None, end)
        if not st.get("available"):
            continue
        code, cls = _stream_evidence(env, st, "Animal-health event reports", t.area_name(a), "animal")
        if cls == "CONTRADICTING" and a != area:
            continue
        from app.models import EvidenceItem

        claim = env.db.query(EvidenceItem.claim).filter_by(investigation_id=env.investigation.id, code=code).scalar()
        findings.append(Finding(agent="animal_health", finding_type="trend" if cls != "CONTRADICTING" else "observation", statement=claim,
                                evidence_codes=[code], metrics={"area": a, "z": st.get("max_recent_z"), "persistence": st.get("persistence"), "classification": cls},
                                direction="supports_activity" if cls == "SUPPORTING" else "neutral"))
    if ev.get("pathogens") and pathogen and pathogen not in ev["pathogens"]:
        code = t.register_evidence(evidence_type="context", claim=f"Animal reports in scope concern {', '.join(ev['pathogens'])}, not {pathogen}; any link would be indirect.",
                                   source_label="Animal-health report metadata", observation_ids=ev.get("ongoing_event_ids", []), area_id=area,
                                   classification="CONTEXTUAL", dependency_group="animal:metadata", payload=ev)
        findings.append(Finding(agent="animal_health", finding_type="caution", evidence_codes=[code],
                                statement=f"Pathogen labels differ between animal reports ({', '.join(ev['pathogens'])}) and the investigated pathogen ({pathogen}).",
                                metrics={"animal_pathogens": ev["pathogens"], "investigated": pathogen}))
        missing.append({"item": "Subtype-level laboratory confirmation linking animal and human/environmental detections", "importance": "high"})
    return AgentOutput(agent="animal_health", findings=findings, missing_information=missing,
                       reasoning_summary="Reviewed official-format animal-health event reports in the area and neighbours; checked pathogen label consistency.")


def genomic(env: AgentEnv, state: InvestigationState) -> AgentOutput:
    area, neighbours, end, pathogen = _ctx(state)
    t = env.tools
    g = t.genomic_summary([area] + neighbours, pathogen, end)
    findings, missing = [], []
    if not g.get("available"):
        missing.append({"item": f"No genomic surveillance metadata for {pathogen} in scope", "importance": "medium"})
        return AgentOutput(agent="genomic", findings=[], missing_information=missing,
                           reasoning_summary="No genomic metadata available; evidence is insufficient for lineage assessment.")
    shift = g["new_lineage_share"] >= 0.3 and g["recent_lineages"]
    code = t.register_evidence(evidence_type="statistical", source_label="Genomic metadata (lineage composition)", observation_ids=g["observation_ids"],
                               area_id=area, classification="SUPPORTING" if shift else "CONTEXTUAL", dependency_group="genomic",
                               is_synthetic=g["is_synthetic"],
                               claim=(f"Lineages not seen in the preceding 22 weeks make up {int(g['new_lineage_share'] * 100)}% of the last 4 weeks' sequences ({', '.join(g['new_lineages_recent'])})."
                                      if shift else f"Recent lineage composition matches the preceding period ({g['records']} records)."),
                               payload={k: g[k] for k in ("baseline_lineages", "recent_lineages", "new_lineages_recent", "new_lineage_share", "records_missing_metadata")})
    findings.append(Finding(agent="genomic", finding_type="trend" if shift else "observation", evidence_codes=[code],
                            statement=("A change in observed lineage composition coincides with the window. Shared lineages do not by themselves show transmission between places."
                                       if shift else "No change in observed lineage composition."),
                            metrics={"new_lineage_share": g["new_lineage_share"], "new_lineages": g["new_lineages_recent"]},
                            direction="supports_activity" if shift else "neutral"))
    if g["geography_conflict_ids"]:
        c2 = t.register_evidence(evidence_type="observation", source_label="Genomic metadata quality check", observation_ids=g["geography_conflict_ids"][:10],
                                 area_id=area, classification="CONTEXTUAL", dependency_group="genomic:quality", quality_status="CONFLICT",
                                 claim=f"{len(g['geography_conflict_ids'])} genomic record(s) carry coordinates inconsistent with their reporting site.",
                                 is_synthetic=g["is_synthetic"], payload={"conflicting_ids": g["geography_conflict_ids"]})
        findings.append(Finding(agent="genomic", finding_type="contradiction", evidence_codes=[c2],
                                statement="Some genomic records have conflicting geographic metadata; their location cannot be used to place cases.",
                                metrics={"conflicts": len(g["geography_conflict_ids"])}))
        missing.append({"item": "Corrected collection location for genomic records with conflicting geography", "importance": "medium"})
    if g["records_missing_metadata"]:
        missing.append({"item": f"Collection metadata for {g['records_missing_metadata']} genomic record(s)", "importance": "low"})
    return AgentOutput(agent="genomic", findings=findings, missing_information=missing,
                       reasoning_summary="Compared recent lineage composition with the preceding period and checked metadata completeness and geographic consistency.")


def geospatial(env: AgentEnv, state: InvestigationState) -> AgentOutput:
    area, neighbours, end, pathogen = _ctx(state)
    t = env.tools
    start = end - timedelta(weeks=8)
    sigs = t.signals_near([area] + neighbours, start, end + timedelta(days=7), exclude=state.get("triggering_signal_ids", []))
    cov = t.coverage([area] + neighbours)
    findings, missing = [], []
    trigger = state["pathogen_context"].get("trigger") or {}
    independent = {}
    for s in sigs:
        src = t.source(uuid.UUID(s["source_id"])) if s.get("source_id") else None
        grp = (src.dependency_group if src and src.dependency_group else s.get("source_id")) + ":" + s["observation_type"]
        independent.setdefault(grp, []).append(s)
    co_streams = sorted({s["observation_type"] for s in sigs if s["observation_type"] != trigger.get("observation_type") or s["area"] != area})
    code = t.register_evidence(
        evidence_type="statistical", source_label="Spatio-temporal co-occurrence analysis", area_id=area,
        observation_ids=[i for s in sigs for i in s["observation_ids"]][:16],
        classification="SUPPORTING" if co_streams else "CONTRADICTING", dependency_group="geo:cooccurrence",
        is_synthetic=state.get("is_synthetic", False),
        claim=(f"{len(sigs)} other active signal(s) within the area and {len(neighbours)} neighbour(s) in the same 8-week window, across streams: {', '.join(co_streams)}."
               if sigs else "No other active signals in the area or its neighbours during the window."),
        payload={"signals": sigs, "independent_groups": list(independent)})
    findings.append(Finding(agent="geospatial", finding_type="relation", evidence_codes=[code],
                            statement=(f"Co-occurring anomalies in {', '.join(co_streams)} near {t.area_name(area)}. Spatial and temporal proximity is association, not evidence of a causal link."
                                       if co_streams else f"The signal is spatially isolated: no co-occurring anomalies near {t.area_name(area)}."),
                            metrics={"cooccurring_signals": len(sigs), "streams": co_streams, "independent_groups": len(independent),
                                     "by_area": {a: [s["observation_type"] for s in sigs if s["area"] == a] for a in [area] + neighbours}},
                            direction="supports_activity" if co_streams else "against_activity"))
    gaps = cov.get("gaps", {})
    if gaps:
        c2 = t.register_evidence(evidence_type="coverage", source_label="Surveillance-site registry", area_id=area, classification="CONTEXTUAL",
                                 dependency_group="registry", claim="Coverage gaps: " + "; ".join(f"{t.area_name(a)} lacks {', '.join(g)}" for a, g in gaps.items()),
                                 payload=cov, is_synthetic=state.get("is_synthetic", False))
        findings.append(Finding(agent="geospatial", finding_type="gap", evidence_codes=[c2],
                                statement=f"{len(gaps)} area(s) in scope lack at least one surveillance stream, limiting corroboration.",
                                metrics={"gaps": gaps}))
        for a, g in gaps.items():
            if "wastewater_plant" in g or "environmental_station" in g:
                missing.append({"item": f"{' / '.join(x.replace('_', ' ') for x in g if x in ('wastewater_plant', 'environmental_station'))} coverage in {t.area_name(a)}", "importance": "medium"})
    prec = (state["pathogen_context"].get("trigger") or {}).get("coordinate_precision")
    if prec and prec != "exact":
        findings.append(Finding(agent="geospatial", finding_type="caution", evidence_codes=[code],
                                statement=f"Trigger location precision is '{prec}'; distances are approximate.", metrics={"coordinate_precision": prec}))
    return AgentOutput(agent="geospatial", findings=findings, missing_information=missing, data={"independent_groups": list(independent)},
                       reasoning_summary=f"Searched {len(neighbours) + 1} area(s) within 60 km for co-occurring signals and audited site coverage.")
