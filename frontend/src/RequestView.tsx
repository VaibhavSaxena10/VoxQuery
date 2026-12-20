import { useEffect, useMemo, useState } from "react";
import { Check, Download, Loader2, RotateCcw, ShieldAlert, X } from "lucide-react";
import { api, ApiError, type CheckResult, type Limits, type Req, type Results, type Warning } from "./api";
import { bytes, clock, int, seconds, statusLabel, statusTone, vq } from "./format";
import { ResultsTable } from "./ResultsTable";

interface Props {
  req: Req;
  number: number | undefined;
  numbers: Record<string, number>;
  requests: Req[];
  limits: Limits | null;
  colors: Record<string, string>;
  results: Results | undefined;
  onUpdate: (r: Req) => void;
  onOpen: (id: string) => void;
  onAskAgain: (question: string) => void;
  onAskFresh: (question: string) => void;
  onResults: (id: string, r: Results) => void;
}

export function RequestView(p: Props) {
  const { req } = p;
  const parent = req.parent_id ? p.requests.find((r) => r.id === req.parent_id) : undefined;
  const child = p.requests.find((r) => r.parent_id === req.id);
  const source = req.reused_from ? p.requests.find((r) => r.id === req.reused_from) : undefined;

  return (
    <article className="request" aria-labelledby="req-title">
      <header className="req-head">
        <h1 id="req-title" className="board-title">
          <span className="req-no">{vq(p.number)}</span>
          {req.question}
        </h1>
        <p className="req-meta">
          <span className={`status tone-${statusTone(req.status)}`}>{statusLabel(req)}</span>
          <span>Asked {clock(req.created_at)}</span>
          {parent && (
            <span>
              Follows{" "}
              <button className="link" onClick={() => p.onOpen(parent.id)}>{vq(p.numbers[parent.id])}</button>
            </span>
          )}
          {req.reused_from && (
            <span>
              Reuses SQL from{" "}
              {source ? <button className="link" onClick={() => p.onOpen(source.id)}>{vq(p.numbers[source.id])}</button>
                : "an earlier request"}
            </span>
          )}
          {child && (
            <span>
              Replaced by{" "}
              <button className="link" onClick={() => p.onOpen(child.id)}>{vq(p.numbers[child.id])}</button>
            </span>
          )}
        </p>
      </header>

      {req.status === "pending_review" && req.reused_from && (
        <div className="notice notice-reused">
          <p>
            <strong>Reused, no AI call.</strong> This question was asked before, and you approved this SQL
            {source ? <> in <button className="link" onClick={() => p.onOpen(source.id)}>{vq(p.numbers[source.id])}</button></> : null}
            {source?.reviewed_at ? ` on ${clock(source.reviewed_at)}` : ""}. It still needs your approval, and runs on
            today's data. Only the SQL is reused, never results.
          </p>
          <button className="btn btn-secondary" onClick={() => p.onAskFresh(req.question)}>
            <RotateCcw size={16} aria-hidden />Ask the AI instead
          </button>
        </div>
      )}
      {req.status === "pending_review" && <Review {...p} />}
      {req.status === "needs_clarification" && <Clarify {...p} />}
      {req.status === "generation_failed" && (
        <div className="notice notice-stop" role="alert">
          <p><strong>The AI couldn't write a query for this.</strong> {req.error}</p>
          <button className="btn btn-secondary" onClick={() => p.onAskAgain(req.question)}>
            <RotateCcw size={16} aria-hidden />Edit and ask again
          </button>
        </div>
      )}
      {req.status === "rejected" && (
        <div className="notice">
          <p><strong>You rejected this query</strong> {req.reviewed_at && `at ${clock(req.reviewed_at)}`}.</p>
          {req.review_reason && <p className="quote">“{req.review_reason}”</p>}
          {!child && (
            <button className="btn btn-secondary" onClick={() => p.onAskAgain(req.question)}>
              <RotateCcw size={16} aria-hidden />Ask again
            </button>
          )}
        </div>
      )}
      {req.status === "executing" && (
        <div className="notice" aria-live="polite"><Loader2 className="spin" size={16} aria-hidden /> Running on BigQuery…</div>
      )}
      {(req.status === "executed" || req.status === "failed") && <Ran {...p} />}
    </article>
  );
}

/* ------------------------------------------------------------------ pending review */

function Review({ req, limits, colors, onUpdate, onOpen, onResults }: Props) {
  const original = req.llm_sql ?? "";
  const [sql, setSql] = useState(original);
  const [showing, setShowing] = useState<"ai" | "edit">("edit");
  const [check, setCheck] = useState<CheckResult | null>(null);
  const [checking, setChecking] = useState(false);
  const [checkError, setCheckError] = useState<{ message: string; problems: string[] } | null>(null);

  const [confirmed, setConfirmed] = useState(false);
  const [reason, setReason] = useState("");
  const [running, setRunning] = useState(false);
  const [runError, setRunError] = useState<{ message: string; problems: string[] } | null>(null);

  const [rejecting, setRejecting] = useState(false);
  const [rejectReason, setRejectReason] = useState("");
  const [regenerate, setRegenerate] = useState(true);
  const [rejectBusy, setRejectBusy] = useState(false);
  const [rejectError, setRejectError] = useState<string | null>(null);

  const edited = sql.trim() !== original.trim();
  const checkedCurrent = check && check.sql.trim() !== "" && edited;
  const tables = checkedCurrent ? check.tables : req.tables_used;
  const sensitive = checkedCurrent ? check.sensitive_tables : req.sensitive_tables;
  const scan = checkedCurrent ? check.estimated_bytes : req.estimated_bytes;
  const needsReason = sensitive.length > 0;
  const canApprove = confirmed && (!needsReason || reason.trim().length > 0) && !running && sql.trim().length > 0;

  useEffect(() => {
    setCheck(null);
    setCheckError(null);
  }, [sql]);

  async function runCheck() {
    setChecking(true);
    setCheckError(null);
    try {
      setCheck(await api.check(req.id, sql));
    } catch (e) {
      setCheckError(e instanceof ApiError ? { message: e.message, problems: e.problems } : { message: "Check failed.", problems: [] });
    } finally {
      setChecking(false);
    }
  }

  async function approve() {
    if (!req.review_hash) return;
    setRunning(true);
    setRunError(null);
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
      setRunError(e instanceof ApiError ? { message: e.message, problems: e.problems } : { message: "Approval failed.", problems: [] });
      setRunning(false);
    }
  }

  async function reject() {
    setRejectBusy(true);
    setRejectError(null);
    try {
      const { request, regenerated } = await api.reject(req.id, rejectReason.trim(), regenerate);
      onUpdate(request);
      if (regenerated) {
        onUpdate(regenerated);
        onOpen(regenerated.id);
      }
    } catch (e) {
      setRejectError(e instanceof ApiError ? e.message : "Reject failed.");
      setRejectBusy(false);
    }
  }

  const warnings = useMemo(() => {
    const order = { high: 0, medium: 1, low: 2 } as const;
    return [...req.warnings].sort((a, b) => order[a.severity] - order[b.severity]);
  }, [req.warnings]);

  return (
    <div className="review">
      <section className="board" aria-label="The AI's query">
        <div className="board-body">
          <h2 className="label">What it returns</h2>
          <p className="lede">{req.explanation}</p>

          {req.assumptions.length > 0 && (
            <>
              <h2 className="label">What the AI assumed</h2>
              <ul className="assumptions">
                {req.assumptions.map((a, i) => <li key={i}>{a}</li>)}
              </ul>
            </>
          )}

          <ul className="chips" aria-label="Tables used">
            {tables.map((t) => (
              <li key={t} className="chip">
                <span className="swatch" style={{ background: colors[t] ?? "#555" }} aria-hidden />
                {t}
                {sensitive.includes(t) && <span className="chip-flag">customer data</span>}
              </li>
            ))}
          </ul>

          <div className="sql-head">
            <label className="label" htmlFor="sql">SQL</label>
            {edited && (
              <div className="seg" role="group" aria-label="Which SQL to show">
                <button aria-pressed={showing === "ai"} onClick={() => setShowing("ai")}>AI's version</button>
                <button aria-pressed={showing === "edit"} onClick={() => setShowing("edit")}>Your edit</button>
              </div>
            )}
            <div className="sql-actions">
              {edited && (
                <>
                  <button className="btn btn-quiet" onClick={() => { setSql(original); setShowing("edit"); }}>
                    <RotateCcw size={15} aria-hidden />Undo edits
                  </button>
                  <button className="btn btn-secondary" onClick={runCheck} disabled={checking}>
                    {checking ? <Loader2 className="spin" size={15} aria-hidden /> : <Check size={15} aria-hidden />}
                    Check my edit
                  </button>
                </>
              )}
            </div>
          </div>
          {showing === "ai" && edited ? (
            <pre className="sql sql-readonly" aria-label="The AI's original SQL">{original}</pre>
          ) : (
            <textarea id="sql" className="sql" spellCheck={false} value={sql}
              rows={Math.min(22, Math.max(6, sql.split("\n").length + 1))}
              onChange={(e) => setSql(e.target.value)} />
          )}
          {edited && !check && !checkError && (
            <p className="hint">You changed the SQL. It will be checked again before it runs; “Check my edit” shows the new cost first.</p>
          )}
          {check && edited && <p className="hint hint-ok">Your edit passes the checks. New scan estimate {bytes(check.estimated_bytes)}.</p>}
          {checkError && <Problem title="Your edit can't run" {...checkError} />}
        </div>

        <dl className="disclosure" aria-label="Disclosure">
          <div><dt>AI saw</dt><dd>schema only{req.parameter_names.length > 0 && `, ${req.parameter_names.length} value${req.parameter_names.length > 1 ? "s" : ""} hidden`}</dd></div>
          <div><dt>Tables</dt><dd className="num">{tables.length}</dd></div>
          <div><dt>Scan</dt><dd className="num">{bytes(scan)}</dd></div>
          <div><dt>Guard</dt><dd>passed{(checkedCurrent ? check.notes : req.guard_notes).length > 0 && ` · ${(checkedCurrent ? check.notes : req.guard_notes).join(" · ")}`}</dd></div>
          <div><dt>Model</dt><dd>{req.model === "reused" ? "none (reused approved SQL)"
            : `${req.model?.split("/").pop()?.replace(":free", "")} · ${seconds(req.latency_ms)}`}</dd></div>
        </dl>
      </section>

      <aside className="side" aria-label="Cost and warnings">
        <section className="panel">
          <h2 className="label">Will scan</h2>
          <p className="huge num">{bytes(scan)}</p>
          {limits && scan != null && <Gauge value={scan} cap={limits.max_bytes_billed} />}
          {limits && (
            <p className="small">
              {scan != null && <>{pctOf(scan, limits.max_bytes_billed)} of the {bytes(limits.max_bytes_billed)} cap. </>}
              BigQuery bills at least 10 MB. Returns up to {int(limits.max_rows)} rows.
            </p>
          )}
        </section>
        <section className="panel">
          <h2 className="label">Warnings{warnings.length > 0 && <span className="num"> · {warnings.length}</span>}</h2>
          {warnings.length === 0 ? (
            <p className="small">No warnings from the rule checks or the AI critic.</p>
          ) : (
            <ul className="warnings">
              {warnings.map((w, i) => <WarningItem key={i} w={w} />)}
            </ul>
          )}
        </section>
      </aside>

      <section className={`decide ${needsReason ? "decide-sensitive" : ""}`} aria-label="Your decision">
        {!rejecting ? (
          <>
            <div className="decide-fields">
              <label className="check">
                <input type="checkbox" checked={confirmed} onChange={(e) => setConfirmed(e.target.checked)} />
                <span>The explanation matches my question</span>
              </label>
              {needsReason && (
                <label className="reason">
                  <span><ShieldAlert size={15} aria-hidden /> Touches {sensitive.join(", ")}. Why do you need it?</span>
                  <input value={reason} onChange={(e) => setReason(e.target.value)} maxLength={1000}
                    placeholder="e.g. monthly conversion report for the sales lead" />
                </label>
              )}
            </div>
            <div className="decide-actions">
              <button className="btn btn-secondary" onClick={() => setRejecting(true)} disabled={running}>
                <X size={16} aria-hidden />Reject
              </button>
              <button className="btn btn-primary btn-big" onClick={approve} disabled={!canApprove}>
                {running ? <Loader2 className="spin" size={18} aria-hidden /> : <Check size={18} aria-hidden />}
                {running ? "Running" : "Approve & run"}
              </button>
            </div>
            {!confirmed && !running && <p className="decide-hint">Tick the box once you've read the explanation. That unlocks Approve.</p>}
            {runError && <Problem title="Not run" {...runError} />}
          </>
        ) : (
          <form className="reject" onSubmit={(e) => { e.preventDefault(); if (rejectReason.trim()) reject(); }}>
            <label className="reason">
              <span>What's wrong with this query?</span>
              <textarea rows={2} value={rejectReason} onChange={(e) => setRejectReason(e.target.value)} maxLength={2000} autoFocus
                placeholder="e.g. “under 2 crore” should exclude exactly 2 crore; only Pune" />
            </label>
            <label className="check">
              <input type="checkbox" checked={regenerate} onChange={(e) => setRegenerate(e.target.checked)} />
              <span>Ask the AI again with this feedback <em>(IDs, emails and phone numbers are removed first)</em></span>
            </label>
            <div className="decide-actions">
              <button type="button" className="btn btn-quiet" onClick={() => setRejecting(false)} disabled={rejectBusy}>Back</button>
              <button type="submit" className="btn btn-danger" disabled={!rejectReason.trim() || rejectBusy}>
                {rejectBusy ? <Loader2 className="spin" size={16} aria-hidden /> : <X size={16} aria-hidden />}
                {regenerate ? (rejectBusy ? "Rejecting and rewriting" : "Reject and rewrite") : "Reject"}
              </button>
            </div>
            {rejectError && <Problem title="Not rejected" message={rejectError} problems={[]} />}
          </form>
        )}
      </section>
    </div>
  );
}

function pctOf(v: number, cap: number): string {
  const p = (v / cap) * 100;
  return p < 1 ? "under 1%" : `${Math.round(p)}%`;
}

function Gauge({ value, cap }: { value: number; cap: number }) {
  const pct = Math.min(100, (value / cap) * 100);
  return (
    <div className="gauge" role="img" aria-label={`${bytes(value)} of the ${bytes(cap)} cap`}>
      <span className="gauge-fill" style={{ ["--pct" as string]: `${Math.max(pct, 0.6)}%` }} />
    </div>
  );
}

function WarningItem({ w }: { w: Warning }) {
  const letter = { high: "H", medium: "M", low: "L" }[w.severity];
  return (
    <li className={`warning sev-${w.severity}`}>
      <span className="sev" aria-label={`${w.severity} severity`}>{letter}</span>
      <span>
        <span className="warn-src">{w.source === "critic" ? "AI critic" : "Rule check"}</span>
        {w.message}
      </span>
    </li>
  );
}

function Problem({ title, message, problems }: { title: string; message: string; problems: string[] }) {
  return (
    <div className="notice notice-stop" role="alert">
      <p><strong>{title}.</strong> {message}</p>
      {problems.length > 0 && <ul>{problems.map((x, i) => <li key={i}>{x}</li>)}</ul>}
    </div>
  );
}

/* ------------------------------------------------------------------ clarification */

function Clarify({ req, onUpdate, onOpen }: Props) {
  const [answer, setAnswer] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function send() {
    setBusy(true);
    setError(null);
    try {
      const next = await api.clarify(req.id, answer.trim());
      onUpdate(next);
      onOpen(next.id);
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Couldn't send your answer.");
      setBusy(false);
    }
  }

  return (
    <section className="board">
      <form className="board-body clarify" onSubmit={(e) => { e.preventDefault(); if (answer.trim()) send(); }}>
        <h2 className="label">The AI needs one detail before it writes SQL</h2>
        <p className="lede clarify-q">{req.clarifying_question}</p>
        <label className="sr-only" htmlFor="answer">Your answer</label>
        <div className="ask ask-inline">
          <input id="answer" value={answer} onChange={(e) => setAnswer(e.target.value)} maxLength={1000} autoFocus
            placeholder="Your answer" disabled={busy} />
          <button className="btn btn-primary" disabled={!answer.trim() || busy}>
            {busy ? <Loader2 className="spin" size={16} aria-hidden /> : null}
            {busy ? "Writing SQL" : "Answer"}
          </button>
        </div>
        {error && <Problem title="Not sent" message={error} problems={[]} />}
      </form>
    </section>
  );
}

/* ------------------------------------------------------------------ ran / failed */

function Ran({ req, results, limits, onAskAgain }: Props) {
  const ttlMin = limits ? Math.round(limits.results_ttl_s / 60) : 30;
  return (
    <div className="ran">
      {req.status === "failed" ? (
        <div className="notice notice-stop" role="alert">
          <p><strong>BigQuery refused to run it.</strong> {req.error}</p>
          <button className="btn btn-secondary" onClick={() => onAskAgain(req.question)}>
            <RotateCcw size={16} aria-hidden />Edit and ask again
          </button>
        </div>
      ) : (
        <dl className="disclosure disclosure-ran">
          <div><dt>Rows</dt><dd className="num">{int(req.row_count)}{req.total_rows != null && req.total_rows > (req.row_count ?? 0) && ` of ${int(req.total_rows)}`}</dd></div>
          <div><dt>Scanned</dt><dd className="num">{bytes(req.bytes_processed)}</dd></div>
          <div><dt>Billed</dt><dd className="num">{bytes(req.bytes_billed)}</dd></div>
          <div><dt>Took</dt><dd className="num">{seconds(req.duration_ms)}</dd></div>
          <div><dt>Approved</dt><dd>{req.reviewer} · {clock(req.reviewed_at)}{req.edited ? " · edited" : ""}</dd></div>
        </dl>
      )}

      {req.review_reason && <p className="small">Reason given: “{req.review_reason}”</p>}

      {req.status === "executed" && (
        results ? (
          <section className="results" aria-label="Results">
            <div className="results-head">
              <h2 className="label">Results{results.truncated && <span> · first {int(results.row_count)} rows</span>}</h2>
              <a className="btn btn-secondary" href={api.csvUrl(req.id)} download>
                <Download size={16} aria-hidden />Download CSV
              </a>
            </div>
            <ResultsTable results={results} />
            <p className="small">Results stay on this computer. The AI never sees them. The CSV can be downloaded for {ttlMin} minutes after running.</p>
          </section>
        ) : (
          <div className="notice">
            <p>Results aren't stored, so they're only shown right after you run a query. The CSV can be downloaded for {ttlMin} minutes after running.</p>
            <div className="row">
              <a className="btn btn-secondary" href={api.csvUrl(req.id)} download><Download size={16} aria-hidden />Download CSV</a>
              <button className="btn btn-quiet" onClick={() => onAskAgain(req.question)}><RotateCcw size={16} aria-hidden />Ask again</button>
            </div>
          </div>
        )
      )}

      <details className="ran-sql">
        <summary>SQL that ran</summary>
        <pre className="sql sql-readonly">{req.final_sql}</pre>
      </details>
    </div>
  );
}
