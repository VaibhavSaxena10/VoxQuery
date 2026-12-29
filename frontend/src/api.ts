// Thin client for the FastAPI backend. Every state-changing call carries X-VoxQuery: 1,
// which the server requires (a page on another site can't add it without a CORS preflight).

export type Status =
  | "pending_review"
  | "needs_clarification"
  | "answered" // you answered the AI's question; the answer continues in a new request
  | "generation_failed"
  | "executing"
  | "executed"
  | "failed"
  | "rejected";

export type Severity = "high" | "medium" | "low";

export interface Warning {
  source: "rule" | "critic";
  severity: Severity;
  message: string;
}

/** One AI call or check. Metadata only: never prompts, values or results. */
export interface TraceEvent {
  job: "route" | "write" | "guard" | "dry_run" | "review" | "recheck";
  ms: number;
  ok: boolean;
  note?: string;
  model?: string;
  tokens_in?: number;
  tokens_out?: number;
  cost?: number; // US dollars, as reported by OpenRouter
}

export interface Req {
  id: string;
  parent_id: string | null;
  reused_from: string | null; // approved request whose SQL was reused (no AI call)
  created_at: string;
  updated_at: string;
  requested_by: string;
  question: string;
  redacted_question: string | null;
  status: Status;
  model: string | null;
  route?: { size: "small" | "large"; reason: string; escalated: string | null } | null; // the orchestrator's choice
  trace?: TraceEvent[] | null; // null for requests made before it was recorded
  attempts: number | null;
  latency_ms: number | null;
  llm_sql: string | null;
  review_hash: string | null;
  explanation: string | null;
  assumptions: string[];
  clarifying_question: string | null;
  tables_used: string[];
  sensitive_tables: string[];
  guard_notes: string[];
  estimated_bytes: number | null;
  warnings: Warning[];
  final_sql: string | null;
  edited: boolean | null;
  reviewer: string | null;
  reviewed_at: string | null;
  review_reason: string | null;
  bytes_processed: number | null;
  bytes_billed: number | null;
  row_count: number | null;
  total_rows: number | null;
  job_id: string | null;
  duration_ms: number | null;
  error: string | null;
  parameter_names: string[];
}

export interface Column {
  name: string;
  type: string;
}

export interface Results {
  columns: Column[];
  rows: unknown[][];
  row_count: number;
  total_rows: number | null;
  truncated: boolean;
  bytes_processed: number | null;
  bytes_billed: number | null;
  cache_hit: boolean;
  job_id: string | null;
  duration_ms: number | null;
}

export interface CheckResult {
  ok: boolean;
  sql: string;
  tables: string[];
  sensitive_tables: string[];
  notes: string[];
  estimated_bytes: number;
}

export interface Limits {
  max_bytes_billed: number;
  max_rows: number;
  default_limit: number;
  results_ttl_s: number;
}

export interface Health {
  ok: boolean;
  identity: string | null;
  expected_identity: string;
  can_read: boolean;
  write_permissions: string[];
  problems: string[];
}

export interface SchemaColumn {
  name: string;
  type: string;
  description?: string;
  note?: string;
  values?: string[];
}

export interface SchemaTable {
  description: string;
  primary_key: string[] | string | null;
  sensitive: boolean;
  columns: SchemaColumn[];
  hidden_columns: string[];
}

export interface Schema {
  project: string;
  dataset: string;
  tables: Record<string, SchemaTable>;
  rules: string[];
  examples: { question: string; sql: string }[];
}

export interface User {
  email: string;
  name: string;
  role: "owner" | "visitor";
  picture: string;
}

/** AI questions today. Reused approved SQL doesn't count. */
export interface Usage {
  used: number;
  limit: number;
  remaining: number;
}

export interface Me {
  mode: "local" | "google";
  user: User;
  usage: Usage | null; // null when there's no sign-in (local mode)
}

export type TryResult =
  | { kind: "sql"; ok: boolean; problems: string[]; notes: string[] }
  | { kind: "question"; redacted: string; hidden: number };

export class ApiError extends Error {
  constructor(public status: number, message: string, public problems: string[] = []) {
    super(message);
  }
}

async function request<T>(path: string, body?: unknown): Promise<T> {
  let res: Response;
  try {
    res = await fetch(path, body === undefined
      ? { headers: { Accept: "application/json" } }
      : {
          method: "POST",
          headers: { "Content-Type": "application/json", Accept: "application/json", "X-VoxQuery": "1" },
          body: JSON.stringify(body),
        });
  } catch {
    throw new ApiError(0, "Can't reach the VoxQuery server. Start it with: python -m app");
  }
  if (res.status === 401) {
    // Signed out or the session expired: back to the sign-in page, keeping where you were.
    window.location.assign("/login" + window.location.hash);
    throw new ApiError(401, "Please sign in again.");
  }
  if (!res.ok) {
    let detail: unknown;
    let problems: string[] = [];
    try {
      const data = await res.json();
      detail = data.detail;
      problems = Array.isArray(data.problems) ? data.problems : [];
    } catch {
      /* not JSON */
    }
    let message = `The server answered ${res.status}.`;
    if (typeof detail === "string") message = detail;
    else if (Array.isArray(detail)) message = detail.map((d) => d?.msg ?? String(d)).join("; ");
    throw new ApiError(res.status, message, problems);
  }
  return res.json() as Promise<T>;
}

export const api = {
  me: () => request<Me>("/api/auth/me"),
  logout: () => request<{ ok: boolean }>("/api/auth/logout", {}),
  health: () => request<Health>("/api/health"),
  schema: () => request<Schema>("/api/schema"),
  limits: () => request<Limits>("/api/limits"),
  tryIt: (text: string) => request<TryResult>("/api/try", { text }),
  list: () => request<Req[]>("/api/queries?limit=500"),
  ask: (question: string, fresh = false) => request<Req>("/api/queries", { question, fresh }),
  check: (id: string, sql: string) => request<CheckResult>(`/api/queries/${id}/check`, { sql }),
  approve: (id: string, body: { sql: string; review_hash: string; confirm_explanation: boolean; reason?: string }) =>
    request<{ request: Req; results: Results | null }>(`/api/queries/${id}/approve`, body),
  reject: (id: string, reason: string, regenerate: boolean) =>
    request<{ request: Req; regenerated: Req | null }>(`/api/queries/${id}/reject`, { reason, regenerate }),
  clarify: (id: string, answer: string) => request<Req>(`/api/queries/${id}/clarify`, { answer }),
  csvUrl: (id: string) => `/api/queries/${id}/results.csv`,
};
