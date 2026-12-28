// What happened inside one step of a request. Every line is a recorded fact; nothing is estimated or filled in.
import type { ReactNode } from "react";
import { X } from "@phosphor-icons/react";
import type { Req, TraceEvent } from "./api";
import { modelName } from "./Path";
import { bytes, int, seconds } from "./format";
import { Redacted } from "./ui";

const JOB: Record<TraceEvent["job"], string> = {
  route: "Chose a model", write: "Wrote the SQL", guard: "SQL guard", dry_run: "BigQuery price check",
  review: "AI critic", recheck: "Checked again after approval",
};

const when = (iso: string | null) =>
  iso ? new Date(iso).toLocaleString("en-IN", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit", second: "2-digit", hour12: false }) : "—";

function gap(from: string, to: string | null): string {
  const s = to ? Math.max(0, Math.round((Date.parse(to) - Date.parse(from)) / 1000)) : 0;
  if (s < 60) return `${s} s`;
  if (s < 3600) return `${Math.floor(s / 60)} min ${s % 60} s`;
  return `${Math.floor(s / 3600)} h ${Math.floor((s % 3600) / 60)} min`;
}

const money = (usd: number) => usd === 0 ? "free" : usd < 0.0001 ? "under $0.0001" : `$${usd.toFixed(4)}`;

function Facts({ rows }: { rows: [string, ReactNode][] }) {
  return <dl className="facts">{rows.filter(([, v]) => v != null && v !== "").map(([k, v]) => <div key={k}><dt>{k}</dt><dd>{v}</dd></div>)}</dl>;
}

/** Each AI call or check, with a bar for its share of the slowest one. */
function Events({ events, empty }: { events: TraceEvent[]; empty: string }) {
  if (events.length === 0) return <p className="fine">{empty}</p>;
  const longest = Math.max(...events.map((e) => e.ms), 1);
  return (
    <ol className="events">
      {events.map((e, i) => (
        <li key={i} className={e.ok ? undefined : "is-bad"}>
          <div className="event-head">
            <strong>{e.ok ? JOB[e.job] : `${JOB[e.job]}: ${e.model ? "no answer" : "rejected"}`}</strong>
            <span className="num">{seconds(e.ms)}</span>
          </div>
          <span className="event-bar" aria-hidden><span style={{ transform: `scaleX(${Math.max(e.ms / longest, 0.01)})` }} /></span>
          {(e.model || e.note) && (
            <p className="event-more">
              {[e.model && modelName(e.model),
                e.tokens_in != null && `${int(e.tokens_in)} tokens in, ${int(e.tokens_out)} out`,
                e.cost != null && money(e.cost), e.note].filter(Boolean).join(" · ")}
            </p>
          )}
        </li>
      ))}
    </ol>
  );
}

const TITLES = ["Asked", "How the SQL was written", "What was checked", "The approval", "The run"];

function Body({ step, r }: { step: number; r: Req }) {
  const trace = r.trace ?? [];
  const old = "Times for each part weren't recorded for this older request.";
  const ai = trace.filter((e) => e.job === "route" || e.job === "write");
  const checks = trace.filter((e) => e.job === "guard" || e.job === "dry_run" || e.job === "review");

  if (step === 0) {
    const hidden = r.parameter_names.length;
    return <Facts rows={[
      ["You typed", `“${r.question}”`],
      ["The AI saw", r.reused_from ? "Nothing. Earlier SQL was reused." : <>“<Redacted text={r.redacted_question ?? r.question} />”</>],
      ["Hidden from the AI", hidden ? `${hidden} ${hidden === 1 ? "value" : "values"}` : "Nothing needed hiding"],
      ["Asked by", r.requested_by],
      ["Ready at", when(r.created_at)],
      ["Follows", r.parent_id && "An earlier request that was rejected or needed a detail"],
    ]} />;
  }
  if (step === 1) {
    if (r.reused_from) return <p>You approved SQL for this question before, so it was reused. No AI call was made.</p>;
    const costs = ai.flatMap((e) => (e.cost != null ? [e.cost] : []));
    return <>
      <Facts rows={[
        ["Written by", r.status === "generation_failed" ? "No model finished it" : modelName(r.model)],
        ["Total time", r.latency_ms != null && seconds(r.latency_ms)],
        ["Tries", r.attempts],
        ["Cost of these calls", costs.length ? money(costs.reduce((a, b) => a + b, 0)) : null],
        ["Orchestrator", r.route && `Chose the ${r.route.size} model${r.route.reason ? `: ${r.route.reason}` : ""}${r.route.escalated ? `. ${r.route.escalated}, so the large model rewrote it` : ""}`],
      ]} />
      <Events events={ai} empty={old} />
    </>;
  }
  if (step === 2) {
    const n = r.warnings.length;
    return <>
      <Facts rows={[
        ["SQL guard", ["Passed", ...r.guard_notes].join(". ")],
        ["Reads", <code>{r.tables_used.join(", ")}</code>],
        ["Customer data", r.sensitive_tables.length ? <code>{r.sensitive_tables.join(", ")}</code> : "None"],
        ["Expected scan", bytes(r.estimated_bytes)],
        ["Warnings", n ? `${n}, highest is ${(["high", "medium", "low"] as const).find((s) => r.warnings.some((w) => w.severity === s))}` : "None"],
      ]} />
      <Events events={checks} empty={old} />
    </>;
  }
  if (step === 3) {
    if (!r.reviewed_at) return <p>Waiting for you. Nothing runs until you approve it.</p>;
    const rejected = r.status === "rejected";
    return <>
      <Facts rows={[
        [rejected ? "Rejected by" : "Approved by", r.reviewer],
        ["When", when(r.reviewed_at)],
        ["Waited", gap(r.created_at, r.reviewed_at)],
        ["SQL edited", rejected ? null : r.edited ? "Yes, before approving" : "No, approved as written"],
        ["Reason", r.review_reason],
        ["Covers", rejected ? null : "This exact SQL, one time"],
      ]} />
      {!rejected && <Events events={trace.filter((e) => e.job === "recheck")} empty={old} />}
    </>;
  }
  return <Facts rows={[
    ["Rows", r.row_count != null && (r.total_rows != null && r.total_rows > r.row_count ? `${int(r.row_count)} of ${int(r.total_rows)}` : int(r.row_count))],
    ["Time in BigQuery", r.duration_ms != null && seconds(r.duration_ms)],
    ["Data scanned", r.bytes_processed != null && bytes(r.bytes_processed)],
    ["Data billed", r.bytes_billed != null && bytes(r.bytes_billed)],
    ["BigQuery job", r.job_id && <code>{r.job_id}</code>],
    ["Problem", r.error],
    ["Results saved", "Never. They are shown to you once."],
  ]} />;
}

export function StepDetail({ step, req, onClose }: { step: number; req: Req; onClose: () => void }) {
  const title = step === 1 && req.status === "needs_clarification" ? "Why it needs your answer" : TITLES[step];
  return (
    <section className="step-panel" id="step-panel" aria-label={title}>
      <header><h2>{title}</h2><button className="icon-btn" onClick={onClose} aria-label="Close details"><X size={20} aria-hidden /></button></header>
      <Body step={step} r={req} />
    </section>
  );
}
