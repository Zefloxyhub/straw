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
