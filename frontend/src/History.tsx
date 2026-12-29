import { useMemo, useState } from "react";
import type { Req, Status } from "./api";
import { bytes, clock, int, vq } from "./format";
import { CustomerTag, StatusBadge } from "./ui";

const FILTERS: { value: Status; label: string }[] = [
  { value: "pending_review", label: "Needs review" },
  { value: "needs_clarification", label: "Needs answer" },
  { value: "answered", label: "Answered" },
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

  const count = (s: Status) => requests.filter((r) => r.status === s).length;
  const filters = FILTERS.filter((f) => count(f.value) > 0 || f.value === status);

  return (
    <section className="page">
      <header className="page-head">
        <h1>History</h1>
        <p>Every question, the SQL the AI wrote and what you decided. Results are never stored.</p>
      </header>

      {requests.length === 0 ? (
        <p className="notice">No questions yet. The first one you ask appears here.</p>
      ) : (
        <>
          <div className="filters">
            <div className="filter-row" role="group" aria-label="Filter by status">
              <button aria-pressed={status === "all"} onClick={() => setStatus("all")}>All <span>{requests.length}</span></button>
              {filters.map((f) => (
                <button key={f.value} aria-pressed={status === f.value} onClick={() => setStatus(f.value)}>
                  {f.label} <span>{count(f.value)}</span>
                </button>
              ))}
            </div>
            <label className="search">
              <span className="sr-only">Search questions</span>
              <input type="search" value={text} onChange={(e) => setText(e.target.value)} placeholder="Search questions" />
            </label>
          </div>

          {shown.length === 0 ? (
            <div className="notice notice-row">
              <p>No requests match.</p>
              <button className="link" onClick={() => { setStatus("all"); setText(""); }}>Clear filters</button>
            </div>
          ) : (
            <div className="table-wrap history-wrap" tabIndex={0} role="region" aria-label="Request history">
              <table className="data history-table">
                <thead>
                  <tr>
                    <th>No.</th><th>Question</th><th>Status</th><th>Tables</th>
                    <th className="n">Est. scan</th><th className="n">Billed</th><th>Asked</th>
                  </tr>
                </thead>
                <tbody>
                  {shown.map((r) => (
                    <tr key={r.id}>
                      <td className="h-no">{vq(numbers[r.id])}</td>
                      <td className="h-q">
                        <button className="row-link" onClick={() => onOpen(r.id)}>{r.question}</button>
                        {r.edited ? <span className="h-note">SQL edited before it ran</span> : null}
                      </td>
                      <td className="h-status"><StatusBadge req={r} /></td>
                      <td className={`h-tables${r.tables_used.length ? "" : " is-none"}`}>
                        {r.tables_used.length ? <code>{r.tables_used.join(", ")}</code> : "—"}
                        {r.sensitive_tables.length > 0 && <CustomerTag />}
                      </td>
                      <td className="n h-num">{bytes(r.estimated_bytes)}</td>
                      <td className="n h-num">{bytes(r.bytes_billed)}</td>
                      <td className="h-when">{clock(r.created_at)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          <p className="fine">{int(shown.length)} of {int(requests.length)} requests</p>
        </>
      )}
    </section>
  );
}
