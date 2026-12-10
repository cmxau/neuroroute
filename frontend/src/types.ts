// Mirrors backend/neuroroute/schemas.py. Nullable cost/tokens mean "unknown", never zero.
export type Route =
  | "DIRECT_FAST" | "RAG_ANSWER" | "TOOL_ASSISTED" | "COMPLEX_SYNTHESIS" | "ESCALATED_VERIFY"
  | "MULTIMODAL" | "SEMANTIC_CACHE" | "UNSUPPORTED_OR_CLARIFY";
export type NodeStatus = "planned" | "running" | "completed" | "failed" | "skipped" | "escalated";
export type Status = "completed" | "stopped" | "failed";
export type BudgetClass = "easy" | "moderate" | "high_risk";

export interface Estimate {
  intent: string; complexity: string; risk: string; needs_retrieval: boolean; needs_tool: boolean; tool: string | null;
  has_media: boolean; modality_decision: string; modality_reason: string; budget_class: BudgetClass; rationale: string;
}
export interface Budget {
  max_nodes: number; max_model_calls: number; max_escalations: number; node_timeout_s: number; deadline_s: number;
  max_cost_usd: number; reasoning: string;
}
export interface PlanNode { id: string; type: string; purpose: string; depends_on: string[]; component: string | null; timeout_s: number; retries: number }
export interface Candidate {
  route: Route; node_types: string[]; expected_cost_usd: number; expected_latency_ms: number; expected_success: number;
  chosen: boolean; rejection_reason: string | null;
}
export interface Plan { route: Route; route_reason: string; nodes: PlanNode[]; candidates: Candidate[] }
export interface NodeRecord {
  node_id: string; node_type: string; component: string | null; provider: string | null; model_id: string | null;
  status: NodeStatus; duration_ms: number | null; input_tokens: number | null; output_tokens: number | null;
  tokens_source: string | null; estimated_cost_usd: number | null; attempt: number; error_code: string | null; error_message: string | null;
}
export interface Confidence {
  score: number; label: string; signals: Record<string, number | boolean | string | null>; calibrated: boolean;
  calibrated_probability: number | null;
}
export interface Source {
  source_id: string; chunk_id: string; source_name: string; retrieval_score: number; rerank_score: number | null;
  excerpt: string; used_in_answer: boolean;
}
export interface Execution {
  total_latency_ms: number; total_tokens: number | null; estimated_cost_usd: number | null; model_calls: number; mode: string;
}
export interface InferResponse {
  request_id: string; status: Status; answer: string | null; route: Route; route_reason: string; termination_reason: string;
  confidence: Confidence | null; sources: Source[]; execution: Execution; trace_url: string;
}
export interface Trace {
  request_id: string; message_preview: string | null; created_at: number; estimate: Estimate; budget: Budget; plan: Plan;
  nodes: NodeRecord[]; sources: Source[]; escalations: string[]; response: InferResponse;
}
export interface TraceSummary {
  request_id: string; created_at: number; message_preview: string | null; route: Route; status: Status; termination_reason: string;
  confidence: number | null; latency_ms: number; cost_usd: number | null; tokens: number | null; model_calls: number; escalations: number;
}
export interface ModelSpec {
  role: string; provider: string; model_id: string; configured: boolean; price_in_per_m: number | null; price_out_per_m: number | null;
}
export interface Health { status: string; mode: string; read_only?: boolean; models: ModelSpec[]; spend: { cap_usd: number; spent_usd: number }; note: string }
export interface MetricsSummary {
  total_requests: number; by_status: Record<string, number>; by_route: Record<string, number>; latency_ms_mean: number | null;
  latency_ms_p50: number | null; latency_ms_p95: number | null; total_tokens: number | null; estimated_cost_usd: number | null;
  escalation_rate: number | null;
}
export interface Analytics {
  total: number;
  by_route: { route: Route; count: number; success_rate: number; latency_mean_ms: number | null; latency_p50_ms: number | null; cost_mean_usd: number | null; confidence_mean: number | null; escalation_rate: number }[];
  terminations: Record<string, number>;
  confidence_bins: { lo: number; hi: number; count: number }[];
  by_node_type: { node_type: string; count: number; failed: number; duration_mean_ms: number | null }[];
  by_model: { model: string; calls: number; tokens: number; cost_usd: number; unknown_cost_calls: number; duration_mean_ms: number | null }[];
  series: { request_id: string; route: Route; latency_ms: number; cost_usd: number | null; confidence: number | null }[];
  retrieval_requests: number; tool_requests: number; cache_hits: number;
}
export interface PolicyAgg {
  n: number; success_rate: number; groundedness: number | null; route_accuracy: number; error_rate: number;
  latency_mean_ms: number | null; latency_p50_ms: number | null; latency_p95_ms: number | null; tokens_mean: number;
  cost_mean_usd: number | null; cost_unknown: number; model_calls_mean: number; escalation_rate: number;
  by_category: Record<string, { n: number; success: number }>;
  repeats: number; conf_auc: number | null;
  success_ci: [number, number, number] | null; cost_ci: [number, number, number] | null; latency_ci: [number, number, number] | null;
}
export type Split = "dev" | "test" | "dev2" | "test2" | "pubdev" | "pub";
export interface PairedMetric { diff: number; lo: number; hi: number; cases: number }
export type Paired = Record<string, { success?: PairedMetric; cost?: PairedMetric; latency?: PairedMetric } | null>;
export interface EvalReport {
  config: { dataset_version: string; tolerance: number; registered_on: string; success_claim: string; v2: { registered_on: string; note: string; repeats: number; noninferiority_margin: number; success_claim: string };
    v3: { registered_on: string; note: string; noninferiority_margin: number; success_claim: string } };
  categories: Record<string, Record<Split, number>>;
  splits: Record<Split, Record<string, PolicyAgg>>;
  paired: Record<Split, Paired>;
  paired_x: Record<Split, Paired>;
  controls: Record<Split, Record<string, Controls>>;
  claim: { text: string; ok: boolean; detail: string }[];
  claim_v2: { text: string; ok: boolean; detail: string }[];
  claim_v3: { text: string; ok: boolean; detail: string }[];
  failures: { policy: string; split: string; case_id: string; category: string; message: string; answer: string; term: string | null }[];
  runs: { run_id: string; started: number; split: string; policies: string[]; models: { role: string; provider: string; model_id: string }[]; estimated_cost_usd: number }[];
  spend_usd: number;
}
export interface PolicyDoc {
  version: number; source: string; fitted_on: string | null; confidence_threshold: Record<BudgetClass, number>;
  escalation_min_delta: number; priors: unknown[]; calibration: { method: string; cv_error: number | null; heldout_error: number | null; heldout_auc: number | null; params: number[] | null } | null;
}
export interface EvalRun { run_id: string; status: "running" | "finished" | "failed"; done: number; total: number; split: string; error: string | null; spent_usd?: number }
export interface CacheStatus { enabled: boolean; threshold: number; entries: number; hits: number; note: string }

export interface Controls {
  policy: string; cases: number; strong_share: number; random_success: number; random_cost: number;
  adaptive_minus_random: { diff: number; lo: number; hi: number } | null; oracle_success: number; oracle_cost: number;
  curve: { p: number; cost: number; success: number }[];
}
