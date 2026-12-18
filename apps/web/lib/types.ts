export interface Observation {
  id: string; observation_type: string; pathogen_id: string | null; pathogen_name: string | null; source_id: string; source_name: string | null;
  source_record_id: string | null; site_id: string | null; site_name: string | null; geographic_area_id: string | null; geographic_area_name: string | null;
  observed_at: string; reported_at: string | null; ingested_at: string; latitude: number | null; longitude: number | null; value: number | null;
  unit: string | null; population_denominator: number | null; quality_flags: string[]; is_synthetic: boolean; data_origin: string;
  provenance_url: string | null; metadata: Record<string, unknown>; detail: Record<string, unknown>; ingestion_run_id: string | null;
}

export interface Signal {
  id: string; code: string; observation_type: string; pathogen_id: string | null; pathogen_name: string | null; geographic_area_id: string | null;
  geographic_area_name: string | null; site_name: string | null; source_name: string | null; detected_at: string; window_start: string; window_end: string;
  observed_value: number | null; baseline_value: number | null; score: number; methods_triggered: string[]; status: string; is_synthetic: boolean;
  persistence_weeks: number | null; data_quality: string | null; latitude: number | null; longitude: number | null; review_note: string | null;
}

export interface UncertaintyComponent { level?: string; value?: number; explanation?: string; [k: string]: unknown }

export interface Evidence {
  id: string; code: string; evidence_type: string; claim: string; source_label: string; source_url: string | null; observation_ids: string[];
  signal_id: string | null; observed_at: string | null; geographic_area_id: string | null; quality_status: string; classification: string;
  dependency_group: string | null; is_synthetic: boolean; produced_by: string; payload: Record<string, unknown>; created_at: string;
}

export interface Hypothesis {
  id: string; code: string; title: string; description: string; category: string; status: string; supporting_evidence_codes: string[];
  contradicting_evidence_codes: string[]; missing_evidence: string[]; assessment: string; support_score: number | null; verification_status: string | null;
}

export interface AgentRun {
  id: string; investigation_id: string; investigation_code?: string; agent_name: string; status: string; started_at: string; finished_at: string | null;
  duration_ms: number | null; provider: string; model: string | null; validation_status: string; tool_call_count: number; llm_calls: number;
  tokens: number; error_count: number; reasoning_summary: string; input_summary?: string; input_evidence_codes?: string[];
  tool_calls?: { tool: string; args: Record<string, unknown>; status: string; result: string; ms: number }[]; output?: Record<string, unknown>;
  errors?: Record<string, unknown>[];
}

export interface Site {
  id: string; code: string; name: string; site_type: string; area: string; latitude: number | null; longitude: number | null; is_candidate: boolean;
  sampling_cost: number; is_synthetic: boolean; last_observed_at: string | null; observations: number; days_since_last: number | null; coordinate_precision: string;
}
