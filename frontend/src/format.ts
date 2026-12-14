import type { Req, Status } from "./api";

const MB = 1024 * 1024;

/** BigQuery bytes as MB / GB, the unit the cost cap is set in. */
export function bytes(n: number | null | undefined): string {
  if (n == null) return "—";
  if (n === 0) return "0 MB";
  const mb = n / MB;
  if (mb >= 1024) return `${(mb / 1024).toFixed(2)} GB`;
  if (mb < 0.01) return "< 0.01 MB";
  if (Number.isInteger(mb)) return `${mb} MB`;
  return `${mb < 10 ? mb.toFixed(2) : mb.toFixed(1)} MB`;
}

export function clock(iso: string | null | undefined): string {
  if (!iso) return "";
  const d = new Date(iso);
  const sameDay = d.toDateString() === new Date().toDateString();
  const time = d.toLocaleTimeString("en-IN", { hour: "2-digit", minute: "2-digit", hour12: false });
  return sameDay ? time : `${d.toLocaleDateString("en-IN", { day: "numeric", month: "short" })} ${time}`;
}

export function seconds(ms: number | null | undefined): string {
  if (ms == null) return "—";
  return ms < 1000 ? `${ms} ms` : `${(ms / 1000).toFixed(1)} s`;
}

export function int(n: number | null | undefined): string {
  return n == null ? "—" : n.toLocaleString("en-IN");
}

/** VQ-0007: requests are numbered in the order they were asked. */
export function vq(n: number | undefined): string {
  return n ? `VQ-${String(n).padStart(4, "0")}` : "VQ-····";
}

export function statusLabel(r: Req): string {
  const labels: Record<Status, string> = {
    pending_review: "Awaiting your review",
    needs_clarification: "Needs your answer",
    generation_failed: "AI couldn't write SQL",
    executing: "Running",
    executed: `Ran · ${int(r.row_count)} ${r.row_count === 1 ? "row" : "rows"}`,
    failed: "Run failed",
    rejected: "Rejected",
  };
  return labels[r.status];
}

export type Tone = "act" | "done" | "stop" | "quiet";

export function statusTone(s: Status): Tone {
  if (s === "pending_review" || s === "needs_clarification") return "act";
  if (s === "executed") return "done";
  if (s === "failed" || s === "generation_failed") return "stop";
  return "quiet";
}

// One fixed colour per table, everywhere it appears (chips, schema page).
const TABLE_HUES = [
  "#0E4D3A", "#C8541A", "#7A3E9D", "#1F5FA8", "#8A6A00", "#A3324A",
  "#2F7D74", "#5B5A2E", "#B0466F", "#3E4B8C", "#6B4A2B",
];

export function tableColors(names: string[]): Record<string, string> {
  return Object.fromEntries(names.map((n, i) => [n, TABLE_HUES[i % TABLE_HUES.length]]));
}
