// Canonical backend contracts (mirror of backend/app/domain).
// The dashboard keeps its local Firestore shape; normalize.ts converts.

export type JobType = "FIXED" | "DEFERRABLE_ATOMIC" | "DEFERRABLE_INTERRUPTIBLE" | "THERMAL";

// (Removed: the Phase-1 CanonicalJob shape. The backend consumes LoadSpec;
// see below. History kept in git.)

// --- Phase 3: load intelligence -------------------------------------------
// Mirrors backend/app/domain/loads.py and core/feasibility.py.
// `null` always means UNKNOWN, never zero: Heliotrope does not guess physical
// values, and the UI must not render an unknown as a real number.

export type ParameterOrigin =
  | "user-configured"
  | "synthetic default"
  | "estimated"
  | "derived"
  | "legacy-inferred";

export interface Assumption {
  field: string;
  origin: ParameterOrigin;
  detail: string;
}

export type RequiredField =
  | "power_kw"
  | "max_power_kw"
  | "duration_minutes"
  | "energy_required_kwh"
  | "min_chunk_minutes"
  | "release_at"
  | "deadline_at"
  | "temperature_band"
  | "thermal_coefficients"
  | "occupancy_window";

export interface ThermalSpec {
  a: number;
  b: number;
  c: number;
  max_power_kw: number;
  resolution_minutes: number;
  temperature_initial_c: number | null;
  temperature_min_c: number;
  temperature_max_c: number;
  temperature_target_c: number | null;
}

export interface LoadSpec {
  id: string;
  participant_id?: string;
  user_input: string;
  normalized_name: string;
  category: string;
  job_type: JobType;
  confidence: number;
  ambiguous: boolean;
  power_kw: number | null;
  max_power_kw: number | null;
  duration_minutes: number | null;
  energy_required_kwh: number | null;
  min_chunk_minutes: number | null;
  release_at: string | null;
  deadline_at: string | null;
  timezone: string;
  thermal: ThermalSpec | null;
  explanation: string;
  assumptions: Assumption[];
  warnings: string[];
  required_fields: RequiredField[];
  alternatives: string[];
}

export interface ClassificationAlternative {
  category: string;
  job_type: JobType;
  weight: number;
  reason: string;
}

export interface Classification {
  name: string;
  input: string;
  category: string;
  job_type: JobType;
  shiftable: boolean;
  confidence: number;
  ambiguous: boolean;
  reason: string;
  matched_rule: string;
  alternatives: ClassificationAlternative[];
  required_fields: RequiredField[];
  thermal_example: string | null;
  assumptions: Assumption[];
}

export interface FeasibilityIssue {
  code: string;
  severity: "error" | "warning";
  message: string;
  field: string | null;
  detail: Record<string, unknown>;
}

export interface FeasibilityReport {
  feasible: boolean;
  errors: FeasibilityIssue[];
  warnings: FeasibilityIssue[];
  checks_run: string[];
}

export interface ClassifyResponse {
  provider: string;
  classification: Classification;
  confidence: number;
  ambiguous: boolean;
  assumptions: Assumption[];
  normalized_load_spec: LoadSpec;
  feasibility: FeasibilityReport;
}

export interface ValidateResponse {
  feasible: boolean;
  checks_run: string[];
  errors: FeasibilityIssue[];
  warnings: FeasibilityIssue[];
  semantics: {
    load_type: JobType;
    shiftable: boolean;
    decision_variable: "none" | "start" | "power" | "power+state";
    primary_requirement: "baseline_occupancy" | "duration" | "energy" | "state_trajectory";
    constraints: string[];
    notes: string;
  };
  explanation: string;
  summary: string;
  metric_inputs: Record<string, unknown>;
}

export interface ClassifyRequest {
  name: string;
  power_kw?: number;
  max_power_kw?: number;
  duration_minutes?: number;
  energy_required_kwh?: number;
  min_chunk_minutes?: number;
  release_wall?: string;
  deadline_wall?: string;
  timezone?: string;
  job_type?: JobType;
}

export interface ExecutionJobState {
  job_id: string;
  participant_id: string;
  status: string;
  scheduled_start: string | null;
  scheduled_end: string | null;
  /** The job's current deadline (end of its last allowed slot). */
  deadline_at?: string | null;
  energy_delivered_kwh: number;
  expected_energy_kwh: number;
  note: string;
}

/** Anti-herding pool: aggregate planned load of other users' active plans. */
export interface PoolSummary {
  applied: boolean;
  active_schedules: number;
  peak_pooled_kw: number;
  beta: number;
}

/** GET /api/v1/pool/stats: the combined planned load of every active schedule. */
export interface PoolStats {
  generated_at: string;
  start: string;
  end: string;
  resolution_minutes: number;
  active_schedules: number;
  active_loads: number;
  total_planned_kwh: number;
  peak_kw: number;
  peak_at: string | null;
  average_kw: number;
  /** Peak divided by average; null when nothing is planned. */
  peak_to_average: number | null;
  slots: Array<{ timestamp: string; kw: number }>;
  pool: {
    enabled: boolean;
    beta: number;
    ref_kw: number;
    scale_kw: number;
  };
}

export interface ExecutionState {
  schedule_id: string;
  lifecycle: string;
  version: number;
  solver_status: string;
  jobs: ExecutionJobState[];
  /** Loads the backend left out of the plan (with reasons). Present on plan/state payloads. */
  left_out?: Array<{ job_id: string; name: string; reason: string }>;
  warnings?: string[];
  /** Present on plan responses. */
  pool?: PoolSummary;
}

export interface ScheduleHistory {  schedule_id: string;
  lifecycle: string;
  versions: Array<{
    version: number;
    created_at: string;
    reason: string;
    solver_status: string;
    carbon_estimate_kg: number | null;
    peak_kw: number | null;
    changed_jobs: Array<{
      job_id: string;
      previous_start: string | null;
      new_start: string | null;
      previous_end: string | null;
      new_end: string | null;
      change_minutes: number;
      reason: string;
    }>;
  }>;
}

export interface ScheduleEventResult {
  state: ExecutionState;
  replan_advised: boolean;
  notes: string[];
  [key: string]: unknown;
}

export type OverrideCommand = "START_NOW" | "PAUSE" | "CANCEL" | "MOVE" | "RUN_ASAP";

export interface ScheduleOverrideBody {
  job_id: string;
  command: OverrideCommand;
  /** ISO-8601 with offset; MOVE only. */
  new_release_at?: string;
  new_deadline_at?: string;
}

export interface ScheduleOverrideResult {
  accepted: boolean;
  state: ExecutionState;
  replanned?: boolean;
  note?: string;
  explanation?: string;
  [key: string]: unknown;
}

export interface CoordinationAggregatePoint {
  timestamp: string;
  baseline_kw: number;
  flexible_kw: number;
  total_kw: number;
  capacity_kw: number;
  utilization: number;
  carbon_intensity: number;
  congestion_score: number;
}

export interface CoordinationCongestionPoint {
  timestamp: string;
  aggregate_kw: number;
  capacity_kw: number;
  utilization: number;
  congestion_score: number;
}

export interface CoordinationResult {
  status: string;
  coordination_mode: "INDEPENDENT" | "COORDINATED";
  participants: Array<{
    participant_id: string;
    inconvenience_score: number;
    delay_minutes: number;
    jobs_shifted: number;
    job_count: number;
    co2_kg: number;
  }>;
  jobs: Array<{
    participant_id: string;
    job_id: string;
    name: string;
    scheduled_start: string;
    scheduled_end: string;
    energy_kwh: number;
    power_kw: number;
    delay_minutes: number;
    carbon_kg: number;
    reason: string;
    load_type?: "FIXED" | "DEFERRABLE_ATOMIC" | "DEFERRABLE_INTERRUPTIBLE" | "THERMAL" | null;
    thermal_min_c?: number | null;
    thermal_max_c?: number | null;
    thermal_trajectory_c?: number[] | null;
  }>;
  aggregate_profile: CoordinationAggregatePoint[];
  congestion_profile: CoordinationCongestionPoint[];
  metrics: {
    total_energy_kwh: number | null;
    total_co2_kg: number | null;
    peak_kw: number | null;
    capacity_violations: number;
    total_delay_minutes: number;
    worst_inconvenience: number;
    participant_count: number;
    job_count: number;
    solve_time_ms: number | null;
  };
  fairness_mode: string;
  solver_status: string;
  reason: string;
  signal_provenance: Record<string, unknown>;
}

export type FeederScenario = "shared-feeder" | "short-deadline" | "campus-microgrid";
export type FeederObjective = "carbon" | "balanced" | "cost";
export type FeederGridSource = "live" | "audited" | "india";

interface ReplayEvent {
  job_id: string;
  timestamp: string;
  missed_start: string;
  status: string;
}

export interface EarlyDeparture {
  checkpoint_minutes: number;
  minimum_kwh: number;
  bays: string[];
  plans: Array<{
    id: "asap" | "coordinated" | "guaranteed";
    status: string;
    co2_kg: number | null;
    cost_inr: number | null;
    charged_kwh_by_bay: Record<string, number[]>;
    at_checkpoint_kwh_by_bay: Record<string, number>;
    min_kwh_at_checkpoint: number | null;
    stranded_bays_at_checkpoint: number | null;
    profile_kw: number[];
  }>;
  pausable_reference_co2_kg: number | null;
  guarantee_extra_co2_kg: number | null;
  carbon_cost_of_readiness_kg: number | null;
  co2_saved_vs_asap_kg: number | null;
  cost_saved_vs_asap_inr: number | null;
}

export type TariffBand = "solar" | "peak" | "night";

export interface FeederTariffInfo {
  label: string;
  currency: string;
  symbol: string;
  timezone: string;
  base_rate_inr_per_kwh: number;
  bands: Record<TariffBand, { label: string; rate_inr_per_kwh: number; adjustment: string }>;
}

export interface ReadinessFrontier {
  points: Array<{
    min_kwh_by_hr2: number;
    status: "OPTIMAL" | "FEASIBLE" | "INFEASIBLE";
    co2_kg: number | null;
    cost_inr: number | null;
    stranded_bays_at_hr2: number | null;
    extra_co2_vs_zero_kg: number | null;
    marginal_gco2_per_kwh_floor: number | null;
    continuous_energy_fits: boolean;
  }>;
  max_feasible_kwh: number;
  discrete_cliff_kwh: number;
  discrete_usable_kwh_hr2: number;
  continuous_headroom_kwh_hr2: number;
  packing_note: string;
}

export interface FeederReplay {
  capacity_kw: number;
  baseline_kw: number;
  slot_minutes: number;
  required_kwh: number;
  deadline: string;
  active_plan: "coordinated" | "guaranteed";
  objective: FeederObjective;
  headroom_freed_kw: number | null;
  readiness_frontier?: ReadinessFrontier;
  thermal_comfort_band_c?: [number, number];
  carbon: {
    type: "LIVE" | "CACHED" | "AUDITED";
    label: string;
    url: string | null;
    fetched_at: string | null;
    window_start: string;
    window_end: string;
    forecast_status?: "unknown";
    source?: string;
    zone?: "IN-WE";
    date?: string;
    temporal_granularity?: "hourly" | "30_minutes" | "15_minutes";
    any_estimated?: boolean;
    sha256?: string;
  };
  tariff: FeederTariffInfo;
  slots: Array<{
    timestamp: string;
    gco2_per_kwh: number;
    tariff_inr_per_kwh: number;
    tariff_band: TariffBand;
  }>;
  comparison: {
    independent: CoordinationResult;
    coordinated: CoordinationResult;
    guaranteed: CoordinationResult | null;
    asap: { status: string; profile_kw: number[]; co2_kg: number | null; cost_inr: number | null };
    costs_inr: {
      independent: number | null;
      asap: number | null;
      coordinated: number | null;
      guaranteed: number | null;
    };
    solver: { solve_time_ms: number | null; relative_gap: number | null } | null;
  };
  diagnostic: { available_kwh: number; extension_minutes: number; retest_status: string } | null;
  early_departure: EarlyDeparture | null;
  recovery: (ReplayEvent & (
    | { version: number; committed_jobs: string[]; profile_kw: number[]; changes: ScheduleHistory["versions"][number]["changed_jobs"] }
    | { reason: string }
  )) | null;
}

export type SignalType = "MARGINAL" | "AVERAGE" | "PROXY" | "SYNTHETIC";

export interface CarbonPointOut {
  timestamp: string;
  carbon_intensity_gco2_per_kwh: number;
}

export interface CarbonSignalResponse {
  start: string;
  end: string;
  resolution_minutes: number;
  signal_type: SignalType;
  source: string;
  points: CarbonPointOut[];
  quality: {
    complete: boolean;
    missing_points: number;
    interpolated_points: number;
    source: string;
    signal_type: SignalType;
    is_forecast: boolean;
  };
}
