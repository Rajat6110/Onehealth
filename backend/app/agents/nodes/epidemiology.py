"""Epidemiology agent: competing hypotheses, evidence assessment and contradiction detection (rule-based)."""
from __future__ import annotations

from app.agents.nodes.base import AgentEnv
from app.agents.state.state import AgentOutput, Finding, HypothesisOut, InvestigationState
from app.ml.fusion.bayes import EvidenceLR, fuse, z_to_lr


def _ev(state):
    return {e["code"]: e for e in state.get("available_evidence", [])}


def assess(state: InvestigationState) -> tuple[list[HypothesisOut], dict, list[dict]]:
    ev = _ev(state)
    findings = state.get("agent_findings", [])
    trigger = state["pathogen_context"].get("trigger") or {}
    area = state["geographic_context"]["area_id"]
    pathogen = state["pathogen_context"].get("pathogen_name") or state["pathogen_context"].get("pathogen_id") or "the pathogen"
    t_ev = state["pathogen_context"].get("trigger_evidence_code")
    persistence = int(trigger.get("persistence_weeks") or 0)
    z_trig = float(trigger.get("score") or 0)

    stat = {c: e for c, e in ev.items() if e["type"] in ("statistical", "signal")}
    supporting = [c for c, e in stat.items() if e["classification"] == "SUPPORTING"]
    local_support = [c for c in supporting if ev[c]["area"] in (area, None) and not str(ev[c]["group"] or "").startswith("geo")]
    neighbour_support = [c for c in supporting if c not in local_support]
    contradicting_local = [c for c, e in stat.items() if e["classification"] == "CONTRADICTING" and e["area"] == area
                           and not str(e["group"] or "").startswith(("reporting", "geo"))]
    # Corroboration means an independent source group in the SAME area; neighbours only add weak context.
    support_groups = {ev[c]["group"] for c in local_support if c != t_ev} - {None}
    geo_iso = [c for c, e in ev.items() if e["group"] == "geo:cooccurrence" and e["classification"] == "CONTRADICTING"]
    peer_against = [c for c, e in ev.items() if str(e["group"] or "").startswith("peer:") and e["classification"] == "CONTRADICTING"]
    peer_for = [c for c, e in ev.items() if str(e["group"] or "").startswith("peer:") and e["classification"] == "SUPPORTING"]
    reporting = [c for c, e in ev.items() if str(e["group"] or "").startswith("reporting")]
    testing_change = [f["evidence_codes"][0] for f in findings if f["metrics"].get("testing_change")]
    testing_stable = [f["evidence_codes"][0] for f in findings if f["metrics"].get("testing_change") is False]
    delay = [f["evidence_codes"][0] for f in findings if (f["metrics"].get("median_delay_days") or 0) >= 10]
    gaps = [f["evidence_codes"][0] for f in findings if f["finding_type"] == "gap" and f["metrics"].get("missing_weeks")]
    freq = [f["evidence_codes"][0] for f in findings if f["agent"] == "environmental" and f["finding_type"] == "caution"]

    # --- H1: genuine change in pathogen activity (Bayesian fusion over independent source groups) ---
    lrs = []
    for c in supporting:
        rel = 0.85 if c in local_support else 0.25
        group = ev[c]["group"] or c
        if c in neighbour_support:
            group = f"neighbour:{group}"
        lrs.append(EvidenceLR(c, z_to_lr((ev[c]["payload"] or {}).get("max_recent_z") or (z_trig if c == t_ev else 4.0)), group, rel))
    for c in contradicting_local + geo_iso + peer_against:
        lrs.append(EvidenceLR(c, 0.45, ev[c]["group"] or c, 0.85))
    if persistence <= 1:
        lrs.append(EvidenceLR(t_ev or "trigger", 0.5, "persistence", 1.0))
    fusion = fuse(0.10, lrs)
    post = fusion["posterior"]
    corroborated = len(support_groups) >= 1 and persistence >= 2
    if post >= 0.7 and corroborated:
        h1s = "SUPPORTED"
    elif post <= 0.2:
        h1s = "CONTRADICTED"
    else:
        h1s = "UNRESOLVED"
    hyps = [HypothesisOut(
        code="H1", category="pathogen_activity", title=f"Change in local {pathogen} activity",
        description=f"The anomaly may be associated with a genuine change in {pathogen} activity in the area.", status=h1s,
        supporting_evidence_codes=supporting, contradicting_evidence_codes=contradicting_local + geo_iso + peer_against,
        missing_evidence=["Laboratory confirmation from clinical specimens", "Additional sampling at uncovered sites"] + (["Data from a second independent stream"] if not support_groups else []),
        assessment=(f"Support estimate {post:.2f} from {fusion['independent_groups']} independent source group(s); "
                    f"{len(support_groups)} corroborating group(s) beyond the trigger. Association only — not outbreak confirmation."),
        support_score=round(post, 3))]

    # --- H2: normal seasonal variation ---
    h2_contra = [t_ev] if t_ev and z_trig >= 3.5 else []
    hyps.append(HypothesisOut(
        code="H2", category="seasonal", title="Normal seasonal variation", description="The increase reflects the usual seasonal pattern.",
        status="CONTRADICTED" if h2_contra else "UNRESOLVED", supporting_evidence_codes=[] if h2_contra else ([t_ev] if t_ev else []),
        contradicting_evidence_codes=h2_contra, missing_evidence=[] if h2_contra else ["Longer history to estimate the seasonal profile"],
        assessment=(f"Values exceed the seasonally adjusted expectation (robust z {z_trig:.1f}); seasonality alone does not explain the signal."
                    if h2_contra else "Seasonal adjustment could not rule this out.")))

    # --- H3: sampling or reporting artefact ---
    h3_sup = sorted(set(freq + delay + gaps))
    h3_con = sorted(set(testing_stable + ([t_ev] if corroborated and t_ev else [])))
    h3s = "SUPPORTED" if h3_sup and not corroborated else ("CONTRADICTED" if corroborated and not h3_sup else "UNRESOLVED")
    hyps.append(HypothesisOut(
        code="H3", category="reporting_artifact", title="Sampling-frequency or reporting artefact",
        description="Changes in sampling intensity, reporting delays or gaps distort the series.", status=h3s,
        supporting_evidence_codes=h3_sup, contradicting_evidence_codes=h3_con,
        missing_evidence=["Laboratory batch and sampling logs"] if h3s != "CONTRADICTED" else [],
        assessment="Reporting changes present without independent corroboration." if h3s == "SUPPORTED" else
                   ("Independent streams corroborate the change and reporting appears stable." if h3s == "CONTRADICTED" else "Mixed indications.")))

    # --- H4: instrument or measurement error ---
    h4_sup = ([t_ev] if persistence <= 1 and t_ev else []) + peer_against + geo_iso
    h4_con = ([t_ev] if persistence >= 2 and t_ev else []) + peer_for + [c for c in local_support if c != t_ev]
    h4s = "SUPPORTED" if persistence <= 1 and not support_groups else ("CONTRADICTED" if persistence >= 2 and (support_groups or peer_for) else "UNRESOLVED")
    hyps.append(HypothesisOut(
        code="H4", category="instrument", title="Instrument malfunction or measurement error",
        description="A single faulty measurement or assay problem produced the excursion.", status=h4s,
        supporting_evidence_codes=sorted(set(h4_sup)), contradicting_evidence_codes=sorted(set(h4_con)),
        missing_evidence=["Repeat measurement of the retained sample", "Laboratory QC records for the run"] if h4s != "CONTRADICTED" else [],
        assessment=("Single-week, uncorroborated excursion — the pattern typical of measurement artefacts." if h4s == "SUPPORTED" else
                    ("Persistent and corroborated; a single faulty measurement is unlikely." if h4s == "CONTRADICTED" else "Cannot be excluded."))))

    clinical_in_play = trigger.get("observation_type") == "clinical" or any("clinical" in str(ev[c]["group"]) for c in local_support)
    if clinical_in_play:
        hyps.append(HypothesisOut(
            code="H5", category="testing_practice", title="Change in testing practice", description="More testing, not more infection, raised case counts.",
            status="SUPPORTED" if testing_change else ("CONTRADICTED" if testing_stable else "UNRESOLVED"),
            supporting_evidence_codes=testing_change, contradicting_evidence_codes=testing_stable,
            missing_evidence=[] if (testing_change or testing_stable) else ["Test volumes for the period"],
            assessment="Test volume rose with flat positivity." if testing_change else ("Test volume stable." if testing_stable else "No test-volume data.")))
    if trigger.get("observation_type") in ("wastewater", "environmental"):
        hyps.append(HypothesisOut(
            code="H6", category="environmental", title="Environmental conditions (dilution, temperature, flow)",
            description="Rainfall, flow or temperature changes altered measured concentrations.", status="UNRESOLVED",
            supporting_evidence_codes=[], contradicting_evidence_codes=[],
            missing_evidence=["Rainfall and plant flow data", "Water temperature"],
            assessment="No weather or flow source is connected; this explanation cannot be assessed yet."))
    hyps.append(HypothesisOut(
        code="H7", category="population", title="Population or catchment change", description="Changes in population served or catchment boundaries.",
        status="UNRESOLVED", supporting_evidence_codes=[], contradicting_evidence_codes=[],
        missing_evidence=["Catchment population estimates for the period"], assessment="Denominators are static in the available data."))

    # --- contradictions between agents for the trigger area ---
    contradictions = []
    local = [f for f in findings if f["metrics"].get("area") in (area, None)]
    pro = [f for f in local if f.get("direction") == "supports_activity"]
    con = [f for f in local if f.get("direction") == "against_activity"]
    for a in pro:
        for b in con:
            if a["agent"] != b["agent"]:
                contradictions.append({"between": [a["agent"], b["agent"]], "supporting": a["statement"], "against": b["statement"],
                                       "evidence_codes": a["evidence_codes"] + b["evidence_codes"]})
    return hyps, fusion, contradictions[:10]


def epidemiology(env: AgentEnv, state: InvestigationState) -> AgentOutput:
    from app.models import Hypothesis

    hyps, fusion, contradictions = assess(state)
    for h in hyps:
        env.db.add(Hypothesis(investigation_id=env.investigation.id, code=h.code, title=h.title, description=h.description, category=h.category,
                              status=h.status, supporting_evidence_codes=h.supporting_evidence_codes,
                              contradicting_evidence_codes=h.contradicting_evidence_codes, missing_evidence=h.missing_evidence,
                              assessment=h.assessment, support_score=h.support_score))
    env.db.flush()
    ranked = sorted([h for h in hyps if h.status == "SUPPORTED"], key=lambda h: -(h.support_score or 0.5))
    findings = []
    for h in hyps:
        codes = h.supporting_evidence_codes or h.contradicting_evidence_codes
        if codes:
            findings.append(Finding(agent="epidemiology", finding_type="observation", evidence_codes=codes[:6],
                                    statement=f"{h.code} {h.title}: {h.status.lower()} — {h.assessment}",
                                    metrics={"hypothesis": h.code, "status": h.status, "support_score": h.support_score}))
    for c in contradictions[:3]:
        findings.append(Finding(agent="epidemiology", finding_type="contradiction", evidence_codes=c["evidence_codes"][:6],
                                statement=f"{c['between'][0]} and {c['between'][1]} disagree: \"{c['supporting'][:120]}\" vs \"{c['against'][:120]}\"",
                                metrics={"between": c["between"]}))
    env.invest_updates = {"competing_hypotheses": [h.model_dump() for h in hyps], "fusion": fusion, "identified_contradictions": contradictions}
    return AgentOutput(agent="epidemiology", findings=findings,
                       missing_information=[{"item": m, "importance": "medium"} for h in hyps if h.status != "CONTRADICTED" for m in h.missing_evidence][:8],
                       data={"leading": ranked[0].code if ranked else None},
                       reasoning_summary=f"Assessed {len(hyps)} competing explanations against {len(state.get('available_evidence', []))} evidence items; "
                                         "observed evidence and interpretation are kept separate, and co-occurrence is treated as association only.")
