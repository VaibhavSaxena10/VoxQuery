import { useMemo, useState } from "react";
import type { Req, Status } from "./api";
import { bytes, clock, int, statusLabel, statusTone, vq } from "./format";

const FILTERS: { value: "all" | Status; label: string }[] = [
  { value: "all", label: "All" },
  { value: "pending_review", label: "Awaiting review" },
  { value: "needs_clarification", label: "Needs answer" },
  { value: "executed", label: "Ran" },
  { value: "rejected", label: "Rejected" },
  { value: "failed", label: "Run failed" },
  { value: "generation_failed", label: "AI failed" },
];

export function History({ requests, numbers, onOpen }: {
  requests: Req[];
  numbers: Record<string, number>;
  onOpen: (id: string) => void;
}) {
  const [status, setStatus] = useState<"all" | Status>("all");
  const [text, setText] = useState("");

  const shown = useMemo(() => {
    const t = text.trim().toLowerCase();
    return requests.filter((r) => (status === "all" || r.status === status) && (!t || r.question.toLowerCase().includes(t)));
  }, [requests, status, text]);

  return (
    <section className="history">
      <h1 className="page-title">History</h1>
      <p className="lede">Every question, what the AI wrote, and what you decided. Results themselves are never stored.</p>
      <div className="filters">
        <label>
          <span className="label">Status</span>
          <select value={status} onChange={(e) => setStatus(e.target.value as "all" | Status)}>
            {FILTERS.map((f) => <option key={f.value} value={f.value}>{f.label}</option>)}
          </select>
        </label>
        <label className="grow">
          <span className="label">Search questions</span>
          <input type="search" value={text} onChange={(e) => setText(e.target.value)} placeholder="e.g. Pune" />
        </label>
      </div>

      {shown.length === 0 ? (
        <div className="notice">
          {requests.length === 0 ? "Nothing asked yet." : "No requests match these filters."}
          {(status !== "all" || text) && (
            <button className="link" onClick={() => { setStatus("all"); setText(""); }}> Clear filters</button>
          )}
        </div>
      ) : (
        <div className="table-wrap" tabIndex={0} aria-label="Request history">
          <table className="data history-table">
            <thead>
              <tr>
                <th>No.</th><th>Question</th><th>Status</th><th>Tables</th>
                <th className="n">Est. scan</th><th className="n">Billed</th><th className="n">Rows</th><th>Asked</th>
              </tr>
            </thead>
            <tbody>
              {shown.map((r) => (
                <tr key={r.id}>
                  <td className="num"><button className="link" onClick={() => onOpen(r.id)}>{vq(numbers[r.id])}</button></td>
                  <td className="q">{r.question}{r.edited ? <span className="tag">edited</span> : null}</td>
                  <td><span className={`status tone-${statusTone(r.status)}`}>{statusLabel(r)}</span></td>
                  <td>{r.tables_used.join(", ") || "—"}{r.sensitive_tables.length > 0 && <span className="tag tag-warn">customer data</span>}</td>
                  <td className="n">{bytes(r.estimated_bytes)}</td>
                  <td className="n">{bytes(r.bytes_billed)}</td>
                  <td className="n">{int(r.row_count)}</td>
                  <td className="nowrap">{clock(r.created_at)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
