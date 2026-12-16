// Typed client for the Straw backend. Every path is prefixed with /api.

import type {
  Account,
  AccountList,
  AccountOverview,
  Admin,
  Config,
  DayPlan,
  EnginePlan,
  ExecutionRun,
  ExecutionRunDetail,
  LoginResult,
  Me,
  TaskPlan,
  TaskRunSummary,
  UploadResult,
  WorkList,
  WorksSummary,
} from "./types";

const TOKEN_KEY = "straw_token";
const USER_KEY = "straw_user";

export class ApiError extends Error {
  status: number;
  constructor(message: string, status: number) {
    super(message);
    this.status = status;
  }
}

let onUnauthorized: (() => void) | null = null;
export function setUnauthorizedHandler(fn: () => void) {
  onUnauthorized = fn;
}

export const session = {
  get token(): string {
    return localStorage.getItem(TOKEN_KEY) ?? "";
  },
  get username(): string {
    return localStorage.getItem(USER_KEY) ?? "";
  },
  set(token: string, username: string) {
    localStorage.setItem(TOKEN_KEY, token);
    localStorage.setItem(USER_KEY, username);
  },
  setUsername(username: string) {
    localStorage.setItem(USER_KEY, username);
  },
  clear() {
    localStorage.removeItem(TOKEN_KEY);
    localStorage.removeItem(USER_KEY);
  },
};

type Method = "GET" | "POST" | "PUT" | "DELETE";

async function request<T>(
  method: Method,
  path: string,
  body?: unknown,
): Promise<T> {
  const headers: Record<string, string> = {};
  const token = session.token;
  if (token) headers["Authorization"] = "Bearer " + token;

  const opts: RequestInit = { method, headers };
  if (body instanceof FormData) {
    opts.body = body;
  } else if (body !== undefined) {
    headers["Content-Type"] = "application/json";
    opts.body = JSON.stringify(body);
  }

  const res = await fetch("/api" + path, opts);

  if (res.status === 401 && path !== "/auth/login") {
    onUnauthorized?.();
    throw new ApiError("Session expired", 401);
  }

  const text = await res.text();
  let data: unknown = null;
  if (text) {
    try {
      data = JSON.parse(text);
    } catch {
      data = text;
    }
  }

  if (!res.ok) {
    const detail = (data as { detail?: unknown } | null)?.detail;
    const msg =
      typeof detail === "string"
        ? detail
        : detail
          ? JSON.stringify(detail)
          : "Error " + res.status;
    throw new ApiError(msg, res.status);
  }

  return data as T;
}

export const api = {
  // auth
  login: (username: string, password: string) =>
    request<LoginResult>("POST", "/auth/login", { username, password }),
  logout: () => request<void>("POST", "/auth/logout").catch(() => {}),
  me: () => request<Me>("GET", "/auth/me"),
  changePassword: (current_password: string, new_password: string) =>
    request<void>("POST", "/auth/password", { current_password, new_password }),
  changeUsername: (new_username: string, password: string) =>
    request<void>("POST", "/auth/username", { new_username, password }),
  admins: () => request<Admin[]>("GET", "/admins"),
  addAdmin: (username: string, password: string) =>
    request<Admin>("POST", "/admins", { username, password }),
  removeAdmin: (id: number) => request<void>("DELETE", "/admins/" + id),

  // accounts
  accountsOverview: () => request<AccountOverview>("GET", "/accounts/overview"),
  accounts: (status?: string) =>
    request<AccountList>(
      "GET",
      "/accounts?limit=200" + (status ? "&status=" + status : ""),
    ),
  addAccount: (email: string, password: string) =>
    request<Account>("POST", "/accounts", { email, password }),
  uploadCsv: (file: File) => {
    const fd = new FormData();
    fd.append("file", file);
    return request<UploadResult>("POST", "/accounts/uploads?wait=true", fd);
  },
  verifyAll: () =>
    request<void>("POST", "/accounts/verify", { include_failed: false }),
  verifyAccount: (id: number) =>
    request<{ account: Account }>("POST", `/accounts/${id}/verify`),

  // works
  worksSummary: () => request<WorksSummary>("GET", "/works/summary"),
  works: (kind?: string) =>
    request<WorkList>(
      "GET",
      "/works?include_removed=true&limit=500" + (kind ? "&kind=" + kind : ""),
    ),
  scanWorks: () => request<void>("POST", "/works/scan"),
  removeWork: (id: number) => request<void>("DELETE", "/works/" + id),
  restoreWork: (id: number) => request<void>("POST", `/works/${id}/restore`),

  // tasker
  tasks: () => request<TaskRunSummary[]>("GET", "/tasks"),
  taskPlan: (id: number) => request<TaskPlan>("GET", "/tasks/" + id),
  buildTask: () => request<TaskRunSummary>("POST", "/tasks", {}),

  // config + schedule
  config: () => request<Config>("GET", "/config"),
  saveConfig: (patch: Partial<Config>) =>
    request<Config>("PUT", "/config", patch),
  schedule: (days = 7) => request<DayPlan[]>("GET", `/schedule?days=${days}`),
  day: (index: number) => request<DayPlan>("GET", `/schedule/day/${index}`),

  // engine
  enginePlan: (dayIndex = 0) =>
    request<EnginePlan>("GET", `/engine/plan?day_index=${dayIndex}`),
  engineRuns: () => request<ExecutionRun[]>("GET", "/engine/runs"),
  engineRun: (id: number) =>
    request<ExecutionRunDetail>("GET", "/engine/runs/" + id),
  startEngineRun: (dayIndex = 0) =>
    request<ExecutionRunDetail>("POST", "/engine/runs", { day_index: dayIndex }),
  stopEngineRun: (id: number) =>
    request<ExecutionRun>("POST", `/engine/runs/${id}/stop`),
};
