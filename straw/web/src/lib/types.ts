// Shapes returned by the Straw backend (/api/*).

export type AccountStatus = "uploaded" | "unverified" | "verified" | "failed";

export interface AccountOverview {
  accounts: Record<AccountStatus, number>;
}

export interface Account {
  id: number;
  email: string;
  status: AccountStatus;
  attempt_count: number;
  last_error: string | null;
}

export interface AccountList {
  items: Account[];
  total: number;
}

export interface UploadResult {
  total_rows: number;
  accepted_count: number;
  duplicate_count: number;
  invalid_count: number;
}

export type WorkKind = "album" | "compilation" | "track" | "episode" | "other";

export interface WorksSummary {
  last_synced: string | null;
  removed: number;
  albums: number;
  compilations: number;
  singles: number;
  episodes: number;
  album_tracks: number;
  total_tracks: number;
}

export interface WorkItem {
  id: number;
  ref_number: number;
  kind: WorkKind;
  title: string | null;
  parent_id: number | null;
  url: string;
  removed: boolean;
}

export interface WorkList {
  items: WorkItem[];
  total: number;
}

export interface TaskRunSummary {
  id: number;
  track_count: number;
  account_count: number;
  per_account: number;
  created_at: string;
}

export interface AssignedTrack {
  ref_number: number;
  title: string | null;
}

export interface TaskPlanAccount {
  email: string;
  track_count: number;
  tracks: AssignedTrack[];
}

export interface TaskPlan {
  run: TaskRunSummary;
  accounts: TaskPlanAccount[];
}

export interface Config {
  auth_url: string;
  work_url: string;
  worker_account_id: string;
  workers_per_day: number;
  batch_size: number;
  batch_interval_minutes: number;
  account_work_minutes: number;
  batch_work_minutes: number;
  day_work_minutes: number;
  // execution-engine playback (drives the platform's own web player)
  play_selector: string;
  play_pause_selector: string;
  play_played_state_selector: string;
  play_like_selector: string;
  play_favourite_selector: string;
  play_follow_selector: string;
  play_dwell_seconds: number;
}

export interface BatchPlan {
  index: number;
  start_offset_minutes: number;
  end_offset_minutes: number;
  account_ids: number[];
}

export interface DayPlan {
  day_index: number;
  workers_per_day: number;
  batch_size: number;
  account_ids: number[];
  batches: BatchPlan[];
  exceeds_day_limit: boolean;
  day_work_minutes: number;
}

// ---- execution engine ----------------------------------------------------

export type ExecutionRunStatus =
  | "pending"
  | "running"
  | "done"
  | "stopped"
  | "failed";

export type PlayStatus = "pending" | "playing" | "played" | "failed" | "skipped";

export interface ExecutionRun {
  id: number;
  task_run_id: number | null;
  day_index: number;
  status: ExecutionRunStatus;
  account_count: number;
  step_count: number;
  batch_count: number;
  note: string | null;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
}

export interface ExecutionStep {
  id: number;
  account_id: number;
  work_item_id: number;
  batch_index: number;
  position: number;
  email: string;
  ref_number: number;
  title: string;
  url: string;
  status: PlayStatus;
  error: string | null;
  started_at: string | null;
  finished_at: string | null;
}

export interface EngineAccountRun {
  account_id: number;
  email: string;
  played: number;
  failed: number;
  total: number;
  steps: ExecutionStep[];
}

export interface EngineBatchRun {
  batch_index: number;
  accounts: EngineAccountRun[];
}

export interface ExecutionRunDetail {
  run: ExecutionRun;
  batches: EngineBatchRun[];
}

export interface PlannedTrack {
  work_item_id: number;
  ref_number: number;
  title: string;
  url: string;
}

export interface PlannedAccount {
  account_id: number;
  email: string;
  track_count: number;
  tracks: PlannedTrack[];
}

export interface PlannedBatch {
  batch_index: number;
  accounts: PlannedAccount[];
}

export interface EnginePlan {
  day_index: number;
  task_run_id: number | null;
  working_accounts: number;
  total_tracks: number;
  batches: PlannedBatch[];
}

export interface Admin {
  id: number;
  username: string;
  created_at: string;
}

export interface LoginResult {
  token: string;
  username: string;
}

export interface Me {
  username: string;
}
