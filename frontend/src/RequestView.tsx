import { useMemo, useState, type FormEvent } from "react";
import { ArrowCounterClockwise, Check, DownloadSimple } from "@phosphor-icons/react";
import { api, ApiError, type CheckResult, type Limits, type Req, type Results, type Warning } from "./api";
import { bytes, clock, int, seconds, vq } from "./format";
import { modelName, Path, stepsFor } from "./Path";
import { ResultsTable } from "./ResultsTable";
import { SqlPane } from "./SqlPane";
import { Busy, CustomerTag, Problem, Redacted, TableList } from "./ui";

interface Props {
  req: Req;
  number: number | undefined;
  numbers: Record<string, number>;
  requests: Req[];
  limits: Limits | null;
  results: Results | undefined;
  busy: boolean; // another question is being written
  onUpdate: (r: Req) => void;
  onOpen: (id: string) => void;
  onAskAgain: (question: string) => void;
  onAskFresh: (question: string) => void;
  onResults: (id: string, r: Results) => void;
}

interface Failure { message: string; problems: string[] }
const failure = (e: unknown, fallback: string): Failure =>
  e instanceof ApiError ? { message: e.message, problems: e.problems } : { message: fallback, problems: [] };

export function RequestView(p: Props) {
  const { req } = p;
  const parent = p.requests.find((r) => r.id === req.parent_id);
  const child = p.requests.find((r) => r.parent_id === req.id);
  const source = p.requests.find((r) => r.id === req.reused_from);
  const ref = (r: Req) => <button className="link" onClick={() => p.onOpen(r.id)}>{vq(p.numbers[r.id])}</button>;

  return (
    <article className="request" aria-labelledby="req-title">
      <header className="req-head">
        <p className="req-meta">
          <span>{vq(p.number)}</span>
          {parent && <span>Follows {ref(parent)}</span>}
          {child && <span>{req.status === "answered" ? "Continued in" : "Replaced by"} {ref(child)}</span>}
        </p>
        <h1 id="req-title">{req.question}</h1>
      </header>
      <Path steps={stepsFor(req)} req={req} />

      {req.status === "pending_review" && req.reused_from && (
        <div className="notice notice-row">
          <p>
            <strong>You approved this SQL before{source?.reviewed_at && `, on ${clock(source.reviewed_at)}`}.</strong>{" "}
            {source && <>It comes from {ref(source)}. </>}It needs your approval again and runs on today's data.
          </p>
          <button className="btn btn-secondary" onClick={() => p.onAskFresh(req.question)} disabled={p.busy}>Ask the AI instead</button>
        </div>
      )}
      {req.status === "pending_review" && <Review {...p} />}
      {req.status === "needs_clarification" && <Clarify {...p} />}
      {req.status === "answered" && (
        <section className="block">
          <h2>The AI asked</h2>
          <p className="lead">{req.clarifying_question}</p>
          <h2>You answered</h2>
          <p className="lead">{req.review_reason}</p>
          {child && <p>The SQL is in {ref(child)}.</p>}
        </section>
      )}
      {req.status === "generation_failed" && (
        <>
          <Problem title="The AI couldn't write a query for this" message={req.error ?? ""} />
          <AskAgain onClick={() => p.onAskAgain(req.question)} />
        </>
      )}
      {req.status === "rejected" && (
        <>
          {req.review_reason && (
            <section className="block">
              <h2>Why you rejected it</h2>
              <p className="lead">{req.review_reason}</p>
            </section>
          )}
          {req.llm_sql && (
            <section className="block">
              <h2>SQL that never ran</h2>
              <SqlPane value={req.llm_sql} sensitive={req.sensitive_tables} label="Rejected SQL" />
            </section>
          )}
          {!child && <AskAgain onClick={() => p.onAskAgain(req.question)} />}
        </>
      )}
      {req.status === "executing" && <p className="lead" role="status">BigQuery is running the query you approved.</p>}
      {(req.status === "executed" || req.status === "failed") && <Ran {...p} />}
    </article>
  );
}

function AskAgain({ onClick }: { onClick: () => void }) {
  return <button className="btn btn-secondary" onClick={onClick}><ArrowCounterClockwise size={16} aria-hidden />Edit and ask again</button>;
}

/* ------------------------------------------------------------------ pending review */

function Review({ req, limits, onUpdate, onOpen, onResults }: Props) {
  const original = req.llm_sql ?? "";
  const [sql, setSql] = useState(original);
  const [showAi, setShowAi] = useState(false);
  // Each outcome remembers the SQL it was for, so a late answer never describes newer text.
  const [check, setCheck] = useState<{ sql: string; result?: CheckResult; error?: Failure } | null>(null);
  const [checking, setChecking] = useState(false);

  const edited = sql.trim() !== original.trim();
  const current = edited && check?.sql === sql ? check : null;
  const passed = current?.result;
  const tables = passed?.tables ?? req.tables_used;
  const sensitive = passed?.sensitive_tables ?? req.sensitive_tables;
  const notes = passed?.notes ?? req.guard_notes;

  async function runCheck() {
    setChecking(true);
    try {
      setCheck({ sql, result: await api.check(req.id, sql) });
    } catch (e) {
      setCheck({ sql, error: failure(e, "The check didn't finish.") });
    } finally {
      setChecking(false);
    }
  }

  const warnings = useMemo(() => {
    const order = { high: 0, medium: 1, low: 2 } as const;
    return [...req.warnings].sort((a, b) => order[a.severity] - order[b.severity]);
  }, [req.warnings]);

  return (
    <div className="review">
      <div className="review-main">
        <section className="block">
          <h2>What it returns</h2>
          <p className="lead">{req.explanation}</p>
        </section>

        <div className="pair">
          <section className="block">
            <h2>Warnings</h2>
            {warnings.length === 0 ? <p>None from the rule checks or the AI critic.</p> : (
              <ul className="warnings">{warnings.map((w, i) => <WarningItem key={i} w={w} />)}</ul>
            )}
          </section>
          <section className="block">
            <h2>What the AI assumed</h2>
            {req.assumptions.length === 0 ? <p>It listed no assumptions.</p> : (
              <ul className="plain">{req.assumptions.map((a, i) => <li key={i}>{a}</li>)}</ul>
            )}
          </section>
        </div>

        <section className="block">
          <div className="sql-head">
            <h2>SQL that will run</h2>
            {edited && (
              <div className="sql-tools">
                <div className="seg" role="group" aria-label="Which SQL to show">
                  <button aria-pressed={!showAi} onClick={() => setShowAi(false)}>Your edit</button>
                  <button aria-pressed={showAi} onClick={() => setShowAi(true)}>AI's version</button>
                </div>
                <button className="btn btn-secondary" onClick={() => { setSql(original); setShowAi(false); }}>Undo edits</button>
                <button className="btn btn-secondary" onClick={runCheck} disabled={checking || !sql.trim()}>
                  {checking && <Busy />}Check edit
                </button>
              </div>
            )}
          </div>
          {showAi && edited
            ? <SqlPane value={original} sensitive={req.sensitive_tables} label="The AI's original SQL" />
            : <SqlPane value={sql} onChange={setSql} original={original} sensitive={sensitive} label="SQL that will run, editable" />}
          <div role="status">
            {!edited && <p className="fine">You can edit it. Changes are checked again before anything runs.</p>}
            {edited && !current && <p className="fine">Edited. “Check edit” shows the new cost and tables before you approve.</p>}
            {passed && <p className="fine fine-ok"><Check size={16} aria-hidden />Your edit passes the checks and would scan {bytes(passed.estimated_bytes)}.</p>}
          </div>
          {current?.error && <Problem title="Your edit can't run" {...current.error} />}
        </section>

        <section className="block">
          <h2>What was checked and sent</h2>
          <dl className="facts">
            <div>
              <dt>Sent to the AI</dt>
              <dd>
                {req.reused_from ? "Nothing. This SQL was reused."
                  : <>“<Redacted text={req.redacted_question ?? req.question} />” and the table descriptions</>}
              </dd>
            </div>
            <div><dt>Reads</dt><dd><TableList tables={tables} sensitive={sensitive} /></dd></div>
            <div><dt>SQL guard</dt><dd>{["Passed", ...notes].join(". ")}</dd></div>
            {req.route && (
              <div><dt>Orchestrator</dt><dd>
                Chose the {req.route.size} model{req.route.reason && `: ${req.route.reason}`}.
                {req.route.escalated && ` ${req.route.escalated}, so the large model rewrote it.`}
              </dd></div>
            )}
            {!req.reused_from && <div><dt>Model</dt><dd>{modelName(req.model)}, {seconds(req.latency_ms)}</dd></div>}
          </dl>
        </section>
      </div>

      <Decision req={req} sql={sql} edited={edited} unchecked={edited && !passed} sensitive={sensitive} limits={limits}
        scan={passed?.estimated_bytes ?? req.estimated_bytes} onUpdate={onUpdate} onOpen={onOpen} onResults={onResults} />
    </div>
  );
}

function Decision({ req, sql, edited, unchecked, sensitive, scan, limits, onUpdate, onOpen, onResults }:
  Pick<Props, "req" | "limits" | "onUpdate" | "onOpen" | "onResults"> &
  { sql: string; edited: boolean; unchecked: boolean; sensitive: string[]; scan: number | null }) {
  const [confirmed, setConfirmed] = useState(false);
  const [reason, setReason] = useState("");
  const [rejecting, setRejecting] = useState(false);
  const [feedback, setFeedback] = useState("");
  const [regenerate, setRegenerate] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<Failure | null>(null);

  const needsReason = sensitive.length > 0;
  const missing = [
    !confirmed && "tick the box",
    needsReason && !reason.trim() && "give a reason",
  ].filter(Boolean);
  const canApprove = missing.length === 0 && !busy && !!sql.trim() && !!req.review_hash;

  async function approve() {
    if (!canApprove || !req.review_hash) return;
    setBusy(true);
    setError(null);
    try {
      const { request, results } = await api.approve(req.id, {
        sql,
        review_hash: req.review_hash,
        confirm_explanation: confirmed,
        reason: reason.trim() || undefined,
      });
      if (results) onResults(req.id, results);
      onUpdate(request);
    } catch (e) {
      setError(failure(e, "The approval didn't go through."));
      setBusy(false);
    }
  }

  async function reject(e: FormEvent) {
    e.preventDefault();
    if (!feedback.trim() || busy) return;
    setBusy(true);
    setError(null);
    try {
      const { request, regenerated } = await api.reject(req.id, feedback.trim(), regenerate);
      onUpdate(request);
      if (regenerated) {
        onUpdate(regenerated);
        onOpen(regenerated.id);
      }
    } catch (err) {
      setError(failure(err, "The rejection didn't go through."));
      setBusy(false);
    }
  }

  if (rejecting) {
    return (
      <form className="decision" onSubmit={reject} aria-labelledby="decision-title">
        <h2 id="decision-title">Reject this query</h2>
        <label className="field">
          <span>What's wrong with it?</span>
          <textarea rows={4} value={feedback} onChange={(e) => setFeedback(e.target.value)} maxLength={2000} autoFocus
            placeholder="Only Pune, and leave out rentals" />
        </label>
        <label className="check">
          <input type="checkbox" checked={regenerate} onChange={(e) => setRegenerate(e.target.checked)} />
          <span>Send this to the AI for a new version. IDs, emails and phone numbers are removed first.</span>
        </label>
        {error && <Problem title="Not rejected" {...error} />}
        <div className="decision-actions">
          <button type="submit" className="btn btn-danger" disabled={!feedback.trim() || busy}>
            {busy && <Busy />}
            {regenerate ? (busy ? "Rewriting" : "Reject and rewrite") : "Reject query"}
          </button>
          <button type="button" className="btn btn-secondary" onClick={() => { setRejecting(false); setError(null); }} disabled={busy}>Back</button>
        </div>
      </form>
    );
  }

  return (
    <section className="decision" aria-labelledby="decision-title">
      <h2 id="decision-title">Your decision</h2>
      <div className="cost">
        <p className="cost-n">{unchecked ? "Cost not checked yet" : `${bytes(scan)} to scan`}</p>
        {!unchecked && scan != null && limits && <Gauge value={scan} cap={limits.max_bytes_billed} />}
        <p>
          {!unchecked && scan != null && limits
            ? `${pctOf(scan, limits.max_bytes_billed)} of the ${bytes(limits.max_bytes_billed)} cap. BigQuery bills at least 10 MB.`
            : "The cost of your edited SQL is checked before it runs."}
        </p>
      </div>
      {needsReason && (
        <label className="field">
          <span><CustomerTag /> Why do you need {sensitive.join(", ")}?</span>
          <textarea rows={2} value={reason} onChange={(e) => setReason(e.target.value)} maxLength={1000}
            placeholder="Monthly conversion report for the sales lead" />
        </label>
      )}
      <label className="check">
        <input type="checkbox" checked={confirmed} onChange={(e) => setConfirmed(e.target.checked)} />
        <span>I read the explanation and it matches my question</span>
      </label>
      {error && <Problem title="Not run" {...error} />}
      <div className="decision-actions">
        <button className="btn btn-primary" onClick={approve} disabled={!canApprove} aria-describedby="decision-hint">
          {busy && <Busy />}
          {busy ? "Running" : edited ? "Approve edited SQL" : "Approve and run"}
        </button>
        <button className="btn btn-secondary" onClick={() => { setRejecting(true); setError(null); }} disabled={busy}>Reject</button>
      </div>
      <p className="decision-hint" id="decision-hint">
        {missing.length > 0 ? `To approve, ${missing.join(" and ")}.`
          : `Runs once, read only${limits ? `, up to ${int(limits.max_rows)} rows` : ""}.`}
      </p>
    </section>
  );
}

function pctOf(v: number, cap: number): string {
  const p = (v / cap) * 100;
  return p < 1 ? "Under 1%" : `${Math.round(p)}%`;
}

function Gauge({ value, cap }: { value: number; cap: number }) {
  const pct = Math.max(1, Math.min(100, (value / cap) * 100));
  return <div className="gauge" aria-hidden><span style={{ width: `${pct}%` }} /></div>;
}

function WarningItem({ w }: { w: Warning }) {
  return (
    <li className={`sev-${w.severity}`}>
      <p className="warn-head"><strong>{w.severity[0].toUpperCase() + w.severity.slice(1)}</strong> from {w.source === "critic" ? "the AI critic" : "a rule check"}</p>
      <p>{w.message}</p>
    </li>
  );
}

/* ------------------------------------------------------------------ clarification */

function Clarify({ req, onUpdate, onOpen }: Props) {
  const [answer, setAnswer] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<Failure | null>(null);

  async function send(e: FormEvent) {
    e.preventDefault();
    if (!answer.trim() || busy) return;
    setBusy(true);
    setError(null);
    try {
      const next = await api.clarify(req.id, answer.trim());
      onUpdate({ ...req, status: "answered", review_reason: answer.trim(), reviewed_at: new Date().toISOString() });
      onUpdate(next);
      onOpen(next.id);
    } catch (err) {
      setError(failure(err, "Your answer wasn't sent."));
      setBusy(false);
    }
  }

  return (
    <form className="decision clarify" onSubmit={send}>
      <h2>The AI asks</h2>
      <p className="clarify-q">{req.clarifying_question}</p>
      <label className="field">
        <span>Your answer</span>
        <input value={answer} onChange={(e) => setAnswer(e.target.value)} maxLength={1000} autoFocus disabled={busy} />
      </label>
      {error && <Problem title="Not sent" {...error} />}
      <div className="decision-actions">
        <button className="btn btn-primary" disabled={!answer.trim() || busy}>
          {busy && <Busy />}{busy ? "Writing SQL" : "Send answer"}
        </button>
      </div>
    </form>
  );
}

/* ------------------------------------------------------------------ ran / failed */

function Ran({ req, results, limits, onAskAgain }: Props) {
  const ttl = limits?.results_ttl_s ?? 1800;
  const csvLive = !!req.reviewed_at && Date.now() - Date.parse(req.reviewed_at) < ttl * 1000;
  const csv = csvLive && (
    <a className="btn btn-secondary" href={api.csvUrl(req.id)} download><DownloadSimple size={16} aria-hidden />Download CSV</a>
  );
  const more = req.total_rows != null && req.total_rows > (req.row_count ?? 0);

  return (
    <>
      {req.status === "failed" ? (
        <>
          <Problem title="BigQuery didn't complete the run" message={req.error ?? ""} />
          <AskAgain onClick={() => onAskAgain(req.question)} />
        </>
      ) : (
        <section className="block">
          <div className="results-head">
            <div>
              <h2>{int(req.row_count)} {req.row_count === 1 ? "row" : "rows"}{more && ` of ${int(req.total_rows)}`}</h2>
              <p className="fine">{bytes(req.bytes_processed)} scanned, {bytes(req.bytes_billed)} billed</p>
            </div>
            {csv}
          </div>
          {results ? (
            <>
              <ResultsTable results={results} />
              <p className="fine">Results stay on this computer and the AI never sees them. The CSV is available for {Math.round(ttl / 60)} minutes after the run.</p>
            </>
          ) : (
            <div className="notice notice-row">
              <p>Results are shown once, right after a run, and never stored. Ask again to see today's data.</p>
              <AskAgain onClick={() => onAskAgain(req.question)} />
            </div>
          )}
        </section>
      )}

      {req.explanation && (
        <section className="block">
          <h2>What it returns</h2>
          <p>{req.explanation}</p>
        </section>
      )}
      {req.review_reason && (
        <section className="block">
          <h2>Reason you gave</h2>
          <p>{req.review_reason}</p>
        </section>
      )}
      <section className="block">
        <h2>SQL that ran{req.edited ? ", with your edits marked" : ""}</h2>
        <SqlPane value={req.final_sql ?? ""} original={req.edited ? req.llm_sql ?? undefined : undefined}
          sensitive={req.sensitive_tables} label="SQL that ran" />
      </section>
    </>
  );
}
