export type Role =
  | "executive" | "logistics_manager" | "procurement_manager" | "inventory_planner" | "analyst" | "data_scientist" | "admin";
export type Severity = "low" | "medium" | "high" | "critical";

export interface User {
  user_id: number;
  email: string;
  full_name: string | null;
  role: Role;
  is_active: boolean;
  last_login_at: string | null;
  created_at: string | null;
}

export interface Meta {
  data_origin?: unknown;
  total?: number;
  page?: number;
  page_size?: number;
  pages?: number;
  sort?: string | null;
  applied_filters?: Record<string, unknown>;
  ignored_filters?: string[];
  as_of?: string;
  notes?: string[];
}
export interface Envelope<T> {
  data: T;
  meta: Meta;
}

export interface Kpi {
  key: string;
  label: string;
  value: number | null;
  unit: string;
  definition: string;
  data_origin: string;
  available: boolean;
  note: string;
  breakdown: Record<string, number>;
}
export interface TrendPoint {
  period: string;
  shipments: number;
  late_shipments: number;
  otd_pct: number | null;
  avg_delay_days_late: number | null;
  sales_net: number;
}
export interface RegionPoint extends Omit<TrendPoint, "period"> {
  order_region: string;
  market: string;
  late_pct: number | null;
  lat: number | null;
  lon: number | null;
}
export interface FilterOptions {
  market: string[];
  order_region: string[];
  shipping_mode: string[];
  customer_segment: string[];
  shipment_status: string[];
  risk_category: Severity[];
  warehouses: { warehouse_id: number; code: string; name: string; market: string }[];
  suppliers: { supplier_id: number; code: string; name: string; country: string }[];
  products: { product_id: number; name: string }[];
  order_dates: { min: string; max: string };
}

export interface Shipment {
  shipment_id: number;
  order_id: number;
  order_date: string;
  market: string;
  order_region: string;
  customer_segment: string;
  shipping_mode: string;
  delivery_status: string;
  is_late: number | null;
  delay_days: number | null;
  promised_date: string;
  actual_date: string | null;
  warehouse_code: string | null;
  carrier_code: string | null;
  units: number;
  order_value: number;
  freight_cost: number | null;
  delay_probability: number | null;
  risk_band: Severity | null;
  model_version: string | null;
}
export interface Driver {
  feature: string;
  value: string | number | null;
  contribution: number;
}
export interface ShipmentDetail extends Shipment {
  events: { event_type: string; event_ts: string; location: string | null; data_origin: string }[];
  predictions: { model: string; version: string; probability: number; risk_band: Severity; batch_id: string; predicted_at: string }[];
}
export interface LiveScore {
  shipment_id: number;
  probability: number;
  predicted_class: number;
  risk_band: Severity;
  top_features: Driver[];
  intervention: string | null;
  model: { name: string; version: string; stage: string; trained_at: string };
  threshold: number;
}

export interface Supplier {
  supplier_id: number;
  code: string;
  name: string;
  country: string;
  region: string;
  tier: number;
  status: string;
  as_of_date: string | null;
  reliability_score: number | null;
  risk_score: number | null;
  risk_category: Severity | null;
  spend_6m: number | null;
  deteriorating: boolean | null;
}
export interface SupplierComponents {
  goodness: Record<string, number>;
  otd: number;
  mean_delay_days: number;
  fill_rate: number;
  defect_rate: number;
  price_cv: number;
  disruption_rate: number;
  disruptions: number;
  spend_share: number;
  sole_source_share: number;
  country_share: number;
  lead_time_days: number;
  exposure_score: number;
  dependency_score: number;
  cancellation_rate: number;
  known_pos: number;
  confidence: string;
  deteriorating: boolean;
  score_label: { risk: string; reliability: string };
}
export interface SupplierDetail extends Supplier {
  components: SupplierComponents | null;
  history: { as_of_date: string; reliability_score: number; risk_score: number; risk_category: Severity }[];
  products: { product_id: number; name: string; is_primary: boolean; unit_cost: number; lead_time_days: number; capacity_per_month: number }[];
}
export interface SupplierMonth {
  po_month: string;
  purchase_orders: number;
  otd_pct: number | null;
  avg_delay_days_late: number | null;
  fill_rate: number | null;
  defect_rate: number | null;
  spend: number;
}
export interface SupplierCompare extends Supplier {
  kpis: Record<"otd" | "mean_delay_days" | "fill_rate" | "defect_rate" | "price_cv" | "spend_share" | "sole_source_share"
    | "lead_time_days" | "disruptions", number | null> & { deteriorating: boolean | null };
}
export interface Alternative {
  supplier_id: number;
  code: string;
  country: string;
  is_primary: boolean;
  unit_cost: number;
  lead_time_days: number;
  moq: number;
  capacity_per_month: number;
  risk_score: number | null;
  risk_category: Severity | null;
  reliability_score: number | null;
}
export interface ScoreMethod {
  method_version: string;
  window_months: number;
  reliability: Record<string, { weight: number; worst: number; best: number }>;
  risk: { weights: Record<string, number>; categories: Record<string, number> };
}

export interface NodeMetrics {
  node_key: string;
  node_type: string;
  label: string;
  in_degree: number | null;
  out_degree: number | null;
  betweenness: number | null;
  pagerank: number | null;
  is_articulation_point: boolean;
  units_lost: number;
  share_units_lost: number;
  value_lost: number;
  regions_cut: number;
  customers_cut: number;
  products_affected: number;
  criticality: Severity | "none";
  risk_score: number | null;
  risk_label: string | null;
}
export interface GraphNode {
  id: string;
  type: "supplier" | "warehouse" | "dc" | "region" | "carrier";
  label: string;
  name: string | null;
  lat: number | null;
  lon: number | null;
  market: string | null;
  country: string | null;
  metrics: NodeMetrics | null;
}
export interface GraphEdge {
  source: string;
  target: string;
  route_id: number;
  kind: "inbound" | "transfer" | "outbound";
  carrier: string;
  mode: string;
  cost: number;
  days: number;
  capacity: number | null;
  units: number;
}
export interface NetworkPath {
  nodes: string[];
  legs: { from: string; to: string; route_id: number; kind: string; carrier: string; mode: string; cost_per_unit: number; transit_days: number }[];
  cost_per_unit: number;
  transit_days: number;
  weight: number;
}
export interface Disruption {
  regions_cut: string[];
  customers_cut: number;
  product_region_pairs_lost: number;
  products_affected: number;
  units_lost: number;
  value_lost: number;
  share_units_lost: number;
  largest_lost_flows: { product_id: number; order_region: string; units: number; value: number; customers: number }[];
}

export interface ForecastProduct {
  product_id: number;
  product_name: string;
  forecast_origin: string;
  segment: string | null;
  model_name: string | null;
  units_30d: number;
  units_60d: number;
  units_90d: number;
}
export interface ForecastSeries {
  product_id: number;
  product_name: string;
  forecast_origin: string;
  history: { week: string; units: number }[];
  forecast: { week: string; yhat: number; yhat_lower: number; yhat_upper: number }[];
}
export interface Policy {
  product_id: number;
  product_name: string;
  warehouse_id: number;
  warehouse_code: string;
  as_of_date: string;
  segment: string;
  protection_weeks: number | null;
  expected_lt_demand: number | null;
  service_level: number | null;
  safety_stock: number | null;
  reorder_point: number | null;
  on_hand: number;
  on_order: number;
  stockout_probability: number | null;
  days_of_supply: number | null;
  action: "reorder" | "ok" | "not_served";
}
export interface Position {
  warehouse_id: number;
  warehouse_code: string;
  product_id: number;
  product_name: string;
  snapshot_date: string;
  on_hand: number;
  on_order: number;
  avg_daily_demand_8w: number;
  days_of_supply: number | null;
}
export interface Transfer {
  candidate_id: number;
  product_name: string;
  from_warehouse: string;
  to_warehouse: string;
  units: number;
  transit_days: number;
  est_cost: number;
  faster_than_supplier: boolean;
}

export interface OptRun {
  run_id: number;
  model: "procurement" | "transfers" | "routing";
  scenario: string;
  purpose: string;
  as_of_date: string;
  window_start: string;
  window_end: string;
  solver: string;
  status: string;
  objective: number | null;
  mip_gap: number | null;
  solve_seconds: number;
  verified: boolean | null;
  baseline_cost: number | null;
  optimized_cost: number | null;
  created_at: string;
}
export interface OptRunDetail extends OptRun {
  baseline: Record<string, number | object> | null;
  optimized: Record<string, number | object> | null;
  violations: unknown[];
  diagnosis: {
    explanation?: string;
    total_slack?: number;
    conflicting_groups?: string[];
    constraints_needing_slack?: { name: string; group: string; above_upper_by: number; below_lower_by: number }[];
  } | null;
}
export interface Recommendation {
  rec_id: number;
  run_id: number;
  rec_type: "purchase_order" | "transfer" | "route";
  product_name: string | null;
  supplier_code: string | null;
  from_warehouse_id: number | null;
  to_warehouse_id: number | null;
  units: number;
  est_cost: number;
  detail: Record<string, string | number> | null;
  status: "proposed" | "approved" | "rejected" | "superseded";
  decision_note: string | null;
}

export interface Alert {
  alert_id: number;
  alert_type: string;
  severity: Severity;
  priority: number;
  status: "open" | "acknowledged" | "resolved";
  title: string;
  entity_type: string;
  entity_id: string;
  recommended_action: string;
  evidence: Record<string, unknown> & { thresholds?: Record<string, number>; data_origin?: string };
  as_of_date: string;
  occurrences: number;
  missed_runs: number;
  created_at: string;
  last_seen_at: string;
  resolution_note: string | null;
}
export interface AlertDetail extends Alert {
  events: { event: string; user_email: string | null; details: Record<string, unknown> | null; created_at: string }[];
  you_may_act: boolean;
}
export interface AlertSettings {
  thresholds: Record<string, Record<string, number>>;
  defaults: Record<string, Record<string, number>>;
  overrides: { rule: string; key: string; value: number; updated_at: string }[];
  roles: Record<string, Role[]>;
}

export type Shock =
  | { type: "supplier_unavailable"; supplier: string }
  | { type: "demand_change"; pct: number }
  | { type: "transport_cost_change"; pct: number }
  | { type: "route_unavailable"; route?: number | "busiest_inbound"; carrier?: string }
  | { type: "lead_time_change"; days: number; supplier: string };
export interface ScenarioSpec {
  name: string;
  shocks: Shock[];
}
export interface ScenarioTemplates {
  templates: ScenarioSpec[];
  limits: { demand_pct: [number, number]; transport_pct: [number, number]; lead_days: [number, number] };
  submit_roles: Role[];
}
export interface ImpactRow {
  key: string;
  kpi: string;
  group: string;
  section: string;
  better: "lower" | "higher" | "none" | null;
  baseline: number | null;
  scenario: number | null;
  reoptimised: number | null;
  scenario_change: number | null;
  reoptimised_change: number | null;
}
export interface ScenarioResult {
  scenario_id: number;
  name: string;
  status: string;
  reused?: boolean;
  created_at?: string;
  impact: ImpactRow[];
  shocks: Shock[];
  runtime_s: number | null;
  data_origin: string;
  procurement?: { reoptimised?: { status: string; verified: boolean }; products_without_supplier?: unknown[] };
  routing?: { reoptimised?: { status: string; verified: boolean } };
  windows?: { inventory_as_of: string; procurement_and_routing: [string, string] };
}
export interface ScenarioRow {
  scenario_id: number;
  name: string;
  status: string;
  runtime_s: number | null;
  created_at: string;
  parameters: { shocks: Shock[] };
}

export interface Approval {
  request_id: number;
  created_at: string;
  action_type: string;
  entity_type: string | null;
  entity_id: string | null;
  summary: string;
  evidence: Record<string, unknown> | null;
  status: "pending" | "approved" | "rejected" | "withdrawn";
  requested_by_role: string | null;
  requested_by: number | null;
  trace_id: number | null;
  decided_at: string | null;
  decision_note: string | null;
}

export interface ModelRow {
  model_id: number;
  name: string;
  version: string;
  stage: string;
  data_snapshot: string | null;
  trained_at: string;
  test_metrics: Record<string, number> | null;
  chosen: Record<string, { model: string; wape: number; naive_wape: number; bias: number; series: number }> | null;
  target: string | null;
  label_note: string | null;
}
export interface ModelDetail extends ModelRow {
  metrics: Record<string, unknown>;
  prediction_batches: { batch_id: string; predictions: number; scored_at: string; mean_probability: number }[];
}
export interface Batch {
  file: string;
  error?: string;
  batch_id: string;
  model: string;
  version: string;
  target: string;
  window: [string, string];
  scored: number;
  bands: Record<Severity, number>;
  predicted_late: number;
  drift?: {
    numeric_psi: Record<string, number>;
    categorical_psi: Record<string, number>;
    features_psi_over_0_2: string[];
    score_distribution: { mean: number; quantiles: number[] };
  };
}

export interface Evidence {
  tag: string;
  tool: string;
  agent: string;
  args: Record<string, unknown>;
  data_origin: string;
  as_of: string | null;
  rows: Record<string, unknown>[];
  rows_total: number;
  notes: string[];
}
export interface AgentAnswer {
  question: string;
  status: string;
  answer: string;
  task_type: string;
  classified_by: string;
  notes: string[] | null;
  llm_calls: number;
  tool_calls: number;
  latency_ms: number;
  trace_id: number;
  model: string | null;
  review_requests: unknown[] | null;
  tokens: number;
  est_cost_usd: number | null;
  steps: { agent: string; tool: string; args: Record<string, unknown>; status: string; error: string | null }[];
  evidence: Evidence[];
}
export interface AgentProgress {
  event: "progress";
  step: string;
  elapsed_ms: number;
  lookups_done: number;
  lookups_planned: number;
  tools?: string[];
  tool?: string;
  status?: string;
  rows?: number | null;
}

export type Health = "ok" | "watch" | "act" | "insufficient_data";
export interface MonitorCheck {
  model_name: string;
  model_version: string;
  check_type: "data_drift" | "performance" | "forecast_accuracy" | "score_validity";
  period_start: string;
  period_end: string;
  n: number;
  status: Health;
  reasons: string[];
  metrics: Record<string, unknown>;
}
export interface MonitorDecision {
  model_name: string;
  model_version: string;
  as_of: string;
  decision: "keep" | "investigate" | "retrain" | "stop_using";
  reasons: string[];
  evidence: Record<string, unknown>;
  decided_at: string;
}
export interface ModelHealth {
  decisions: MonitorDecision[];
  checks: MonitorCheck[];
  policy: { shipment_delay: { performance: { max_roc_auc_drop: number } } };
}
export interface AiUsage {
  overall: Record<
    "questions" | "written_by_llm" | "from_tables" | "failed" | "refused" | "llm_draft_rejected" | "with_llm_error" | "over_budget", number
  > & Record<"llm_calls" | "tool_calls" | "prompt_tokens" | "completion_tokens" | "est_cost_usd" | "max_tokens_one_question" | "p50_ms" | "p95_ms", number | null>;
  by_day: { day: string; questions: number; tokens: number | null; p95_ms: number | null; failed: number }[];
  by_tool: { tool: string; calls: number; failed_calls: number; retries: number; p50_ms: number | null; p95_ms: number | null }[];
  by_model: { model: string; questions: number; tokens: number | null; est_cost_usd: number | null; p50_ms: number | null; p95_ms: number | null }[];
  tool_errors: { tool: string; error: string; times: number; last_seen: string }[];
  documents: { status: string; questions: number; tokens: number | null; p50_ms: number | null; p95_ms: number | null }[];
  last_24_hours: { model: string; tokens: number; requests: number }[];
  limits: { max_tokens_per_question: number; max_cost_usd_per_question: number; free_tokens_per_day: number; free_requests_per_day: number };
}
export interface RequestStats {
  since: string;
  requests: number;
  server_errors: number;
  endpoints: { endpoint: string; requests: number; client_errors: number; server_errors: number; p50_ms: number; p95_ms: number; max_ms: number }[];
}
export interface EvaluationSummary {
  generated_at: string;
  areas: { area: string; result: "pass" | "partly" | "fail"; headline: string; detail: string }[];
}

export interface Trace {
  trace_id: number;
  created_at: string;
  user_role: string;
  question: string;
  task_type: string;
  status: string;
  llm_calls: number;
  tool_calls: number;
  latency_ms: number;
  model: string | null;
}
export interface Citation {
  tag: string;
  doc_id: string;
  section: string;
  title?: string;
}
export interface KnowledgeAnswer {
  status: string;
  answer: string;
  citations: Citation[];
  flags: string[];
  model: string | null;
  latency_ms: number;
}
export interface Report {
  markdown: string;
  summary: string[];
  summary_source: string;
  notes: string[];
  latency_ms: number;
}
export interface AuditRow {
  audit_id: number;
  created_at: string;
  user_email: string | null;
  action: string;
  entity_type: string | null;
  entity_id: string | null;
  details: Record<string, unknown> | null;
}
export interface Permission {
  method: string;
  path: string;
  roles: Role[] | "public";
  allowed_for_you: boolean;
}
