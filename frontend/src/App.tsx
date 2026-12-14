import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { ShieldCheck, ShieldAlert, Loader2, ArrowRight } from "lucide-react";
import { api, ApiError, type Health, type Limits, type Req, type Results, type Schema } from "./api";
import { clock, statusLabel, statusTone, tableColors, vq } from "./format";
import { RequestView } from "./RequestView";
import { History } from "./History";
import { SchemaView } from "./SchemaView";

type View = "review" | "history" | "schema";

// Deep links: #/q/<id>, #/history, #/schema
function readHash(): { view: View; id: string | null } {
  const h = window.location.hash.replace(/^#\/?/, "");
  if (h.startsWith("q/")) return { view: "review", id: h.slice(2) || null };
  if (h === "history" || h === "schema") return { view: h, id: null };
  return { view: "review", id: null };
}

export function App() {
  const initial = useMemo(readHash, []);
  const [view, setView] = useState<View>(initial.view);
  const [requests, setRequests] = useState<Req[]>([]);
  const [selectedId, setSelectedId] = useState<string | null>(initial.id);
  const [results, setResults] = useState<Record<string, Results>>({});
  const [schema, setSchema] = useState<Schema | null>(null);
  const [limits, setLimits] = useState<Limits | null>(null);
  const [health, setHealth] = useState<Health | "checking" | "unreachable">("checking");
  const [loadError, setLoadError] = useState<string | null>(null);

  const [draft, setDraft] = useState("");
  const [asking, setAsking] = useState<string | null>(null);
  const [askError, setAskError] = useState<string | null>(null);
  const askRef = useRef<HTMLTextAreaElement>(null);

  const refresh = useCallback(async () => {
    try {
      setRequests(await api.list());
      setLoadError(null);
    } catch (e) {
      setLoadError(e instanceof ApiError ? e.message : "Couldn't load your requests.");
    }
  }, []);

  useEffect(() => {
    refresh();
    api.schema().then(setSchema).catch(() => undefined);
    api.limits().then(setLimits).catch(() => undefined);
    api.health().then(setHealth).catch(() => setHealth("unreachable"));
  }, [refresh]);

  useEffect(() => {
    const target = view === "review" ? (selectedId ? `#/q/${selectedId}` : "#/") : `#/${view}`;
    if (window.location.hash !== target) history.replaceState(null, "", target);
  }, [view, selectedId]);

  useEffect(() => {
    const onHash = () => {
      const h = readHash();
      setView(h.view);
      setSelectedId(h.id);
    };
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, []);

  // Requests are numbered in the order they were asked (oldest = 1).
  const numbers = useMemo(() => {
    const out: Record<string, number> = {};
    [...requests].reverse().forEach((r, i) => (out[r.id] = i + 1));
    return out;
  }, [requests]);

  const colors = useMemo(() => tableColors(Object.keys(schema?.tables ?? {})), [schema]);
  const selected = requests.find((r) => r.id === selectedId) ?? null;

  const upsert = useCallback((rec: Req) => {
    setRequests((prev) => {
      const i = prev.findIndex((r) => r.id === rec.id);
      if (i === -1) return [rec, ...prev];
      const next = [...prev];
      next[i] = rec;
      return next;
    });
  }, []);

  async function ask(question: string) {
    const q = question.trim();
    if (!q || asking) return;
    setAsking(q);
    setAskError(null);
    setSelectedId(null);
    setView("review");
    try {
      const rec = await api.ask(q);
      upsert(rec);
      setSelectedId(rec.id);
      setDraft("");
    } catch (e) {
      setAskError(e instanceof ApiError ? e.message : "Something went wrong while asking.");
    } finally {
      setAsking(null);
    }
  }

  function open(id: string) {
    setSelectedId(id);
    setView("review");
  }

  function askAgain(question: string) {
    setDraft(question);
    setSelectedId(null);
    setView("review");
    requestAnimationFrame(() => askRef.current?.focus());
  }

  return (
    <div className="shell">
      <header className="topbar">
        <a className="brand" href="/" onClick={(e) => { e.preventDefault(); setView("review"); setSelectedId(null); }}>
          VoxQuery
        </a>
        <nav aria-label="Main">
          {(
            [
              ["review", "Review"],
              ["history", "History"],
              ["schema", "What the AI sees"],
            ] as const
          ).map(([key, label]) => (
            <button key={key} className="nav-link" aria-current={view === key ? "page" : undefined}
              onClick={() => setView(key)}>
              {label}
            </button>
          ))}
        </nav>
        <ConnectionBadge health={health} />
      </header>

      <div className={`frame view-${view}`}>
        <aside className="rail" aria-label="Requests">
          <div className="rail-head">
            <h2>Requests</h2>
            <button className="rail-new" onClick={() => askAgain("")}>New question</button>
          </div>
          {loadError && <p className="rail-note">{loadError}</p>}
          {!loadError && requests.length === 0 && (
            <p className="rail-note">Nothing asked yet. Your questions and every decision on them are kept here.</p>
          )}
          <ol className="rail-list">
            {requests.map((r) => (
              <li key={r.id}>
                <button className={`rail-item tone-${statusTone(r.status)}`}
                  aria-current={r.id === selectedId && view === "review" ? "true" : undefined}
                  onClick={() => open(r.id)}>
                  <span className="rail-no">{vq(numbers[r.id])}</span>
                  <span className="rail-status">{statusLabel(r)}</span>
                  <span className="rail-q">{r.question}</span>
                  <span className="rail-meta">
                    {clock(r.created_at)}
                    {r.sensitive_tables.length > 0 && <span className="rail-flag">customer data</span>}
                  </span>
                </button>
              </li>
            ))}
          </ol>
        </aside>

        <main className="work" id="main">
          {view === "review" && (
            <>
              <form className="ask" onSubmit={(e) => { e.preventDefault(); ask(draft); }}>
                <label htmlFor="question" className="sr-only">Ask a question about the real estate data</label>
                <textarea id="question" ref={askRef} rows={1} value={draft} disabled={!!asking}
                  placeholder="Ask about the real estate data, e.g. 3 BHK flats for sale in Pune under 1.5 crore"
                  onChange={(e) => setDraft(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); ask(draft); }
                  }} />
                <button type="submit" className="btn btn-primary" disabled={!draft.trim() || !!asking}>
                  {asking ? <Loader2 className="spin" aria-hidden size={18} /> : <ArrowRight aria-hidden size={18} />}
                  {asking ? "Writing SQL" : "Ask"}
                </button>
              </form>

              {asking && <Writing question={asking} />}
              {askError && !asking && (
                <div className="notice notice-stop" role="alert">
                  <strong>Couldn't ask.</strong> {askError}
                </div>
              )}
              {!asking && selected && (
                <RequestView key={selected.id} req={selected} number={numbers[selected.id]} numbers={numbers}
                  requests={requests} limits={limits} colors={colors} results={results[selected.id]}
                  onUpdate={upsert} onOpen={open} onAskAgain={askAgain}
                  onResults={(id, res) => setResults((p) => ({ ...p, [id]: res }))} />
              )}
              {!asking && !selected && !askError && <Empty requests={requests} numbers={numbers} onOpen={open} />}
            </>
          )}
          {view === "history" && <History requests={requests} numbers={numbers} onOpen={open} />}
          {view === "schema" && <SchemaView schema={schema} colors={colors} />}
        </main>
      </div>
    </div>
  );
}

function ConnectionBadge({ health }: { health: Health | "checking" | "unreachable" }) {
  if (health === "checking") return <span className="conn conn-wait">Checking BigQuery access…</span>;
  if (health === "unreachable") return <span className="conn conn-bad"><ShieldAlert size={15} aria-hidden />Server not reachable</span>;
  if (health.ok) {
    return (
      <span className="conn conn-ok" title={`Connected as ${health.identity ?? ""}. It can read, and cannot change, the dataset.`}>
        <ShieldCheck size={15} aria-hidden />Read-only · {health.identity?.split("@")[0]}
      </span>
    );
  }
  return (
    <span className="conn conn-bad" title={health.problems.join(" ")}>
      <ShieldAlert size={15} aria-hidden />Not read-only: queries blocked
    </span>
  );
}

function Writing({ question }: { question: string }) {
  const [t, setT] = useState(0);
  useEffect(() => {
    const id = setInterval(() => setT((s) => s + 1), 1000);
    return () => clearInterval(id);
  }, []);
  return (
    <section className="board board-wait" aria-live="polite">
      <div className="board-body">
        <h1 className="board-title">{question}</h1>
        <p className="lede">
          The AI is writing SQL from the schema only. It never sees your rows. Usually 4 to 10 seconds
          {t > 0 && <> · <span className="num">{t} s</span></>}
        </p>
        <div className="skeleton" aria-hidden><span /><span /><span /></div>
      </div>
    </section>
  );
}

function Empty({ requests, numbers, onOpen }: { requests: Req[]; numbers: Record<string, number>; onOpen: (id: string) => void }) {
  const waiting = requests.filter((r) => r.status === "pending_review" || r.status === "needs_clarification");
  return (
    <section className="empty">
      <h1>Ask in English. Nothing runs until you approve it.</h1>
      <ol className="steps">
        <li><strong>You ask.</strong> The AI writes SQL from the table descriptions, never from your data.</li>
        <li><strong>You review.</strong> Check the plain-English explanation, the warnings and the cost.</li>
        <li><strong>You approve.</strong> It runs read-only, and the results come back to you alone.</li>
      </ol>
      {waiting.length > 0 && (
        <div className="waiting">
          <h2>{waiting.length === 1 ? "One request is waiting for you" : `${waiting.length} requests are waiting for you`}</h2>
          <ul>
            {waiting.slice(0, 4).map((r) => (
              <li key={r.id}>
                <button className="link" onClick={() => onOpen(r.id)}>
                  <span className="num">{vq(numbers[r.id])}</span> {r.question}
                </button>
              </li>
            ))}
          </ul>
        </div>
      )}
    </section>
  );
}
