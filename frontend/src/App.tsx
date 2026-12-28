import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Loader2, ShieldAlert, ShieldCheck } from "lucide-react";
import { api, ApiError, type Health, type Limits, type Req, type Results, type Schema } from "./api";
import { clock, statusLabel, statusTone, vq } from "./format";
import { Home } from "./Home";
import { History } from "./History";
import { Path, WRITING_STEPS } from "./Path";
import { RequestView } from "./RequestView";
import { SchemaView } from "./SchemaView";
import { Mark } from "./ui";

type View = "review" | "history" | "schema";
type HealthState = Health | "checking" | "unreachable";

// Deep links: #/q/<id>, #/history, #/schema. Anything else is the ask screen.
function readHash(): { view: View; id: string | null } {
  const h = window.location.hash.replace(/^#\/?/, "");
  if (h.startsWith("q/")) return { view: "review", id: h.slice(2) || null };
  if (h === "history" || h === "schema") return { view: h, id: null };
  return { view: "review", id: null };
}

export function App() {
  const [{ view, id: selectedId }, setPlace] = useState(readHash);
  const [requests, setRequests] = useState<Req[]>([]);
  const [loaded, setLoaded] = useState(false);
  const [results, setResults] = useState<Record<string, Results>>({});
  const [schema, setSchema] = useState<Schema | null>(null);
  const [schemaError, setSchemaError] = useState<string | null>(null);
  const [limits, setLimits] = useState<Limits | null>(null);
  const [health, setHealth] = useState<HealthState>("checking");
  const [loadError, setLoadError] = useState<string | null>(null);

  const [draft, setDraft] = useState("");
  const [asking, setAsking] = useState<string | null>(null);
  const [askError, setAskError] = useState<string | null>(null);
  const work = useRef<HTMLElement>(null);

  // The address is the source of truth for where you are, so Back and Forward work.
  const go = useCallback((next: View, id: string | null = null) => {
    const hash = next === "review" ? (id ? `#/q/${id}` : "#/") : `#/${next}`;
    if (window.location.hash !== hash) window.location.hash = hash;
    setPlace({ view: next, id });
  }, []);
  const open = useCallback((id: string) => go("review", id), [go]);

  useEffect(() => {
    const onHash = () => setPlace(readHash());
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, []);

  useEffect(() => {
    work.current?.scrollTo(0, 0);
    window.scrollTo(0, 0);
  }, [view, selectedId]);

  useEffect(() => {
    api.list()
      .then((r) => setRequests(r))
      .catch((e) => setLoadError(e instanceof ApiError ? e.message : "Couldn't load your requests."))
      .finally(() => setLoaded(true));
    api.schema().then(setSchema).catch((e) => setSchemaError(e instanceof Error ? e.message : "Unknown error."));
    api.limits().then(setLimits).catch(() => undefined);
    api.health().then(setHealth).catch(() => setHealth("unreachable"));
  }, []);

  // Requests are numbered in the order they were asked (oldest = 1).
  const numbers = useMemo(() => {
    const out: Record<string, number> = {};
    [...requests].reverse().forEach((r, i) => (out[r.id] = i + 1));
    return out;
  }, [requests]);

  const selected = requests.find((r) => r.id === selectedId) ?? null;

  useEffect(() => {
    const name = view === "history" ? "History" : view === "schema" ? "What the AI sees"
      : selected ? `${vq(numbers[selected.id])} ${selected.question}` : null;
    document.title = name ? `${name} | VoxQuery` : "VoxQuery: approve AI-written SQL before it runs";
  }, [view, selected, numbers]);

  const upsert = useCallback((rec: Req) => {
    setRequests((prev) => {
      const i = prev.findIndex((r) => r.id === rec.id);
      if (i === -1) return [rec, ...prev];
      const next = [...prev];
      next[i] = rec;
      return next;
    });
  }, []);

  async function ask(question: string, fresh = false) {
    const q = question.trim();
    if (!q || asking) return;
    setAsking(q);
    setAskError(null);
    go("review");
    try {
      const rec = await api.ask(q, fresh);
      upsert(rec);
      open(rec.id);
      setDraft("");
    } catch (e) {
      setDraft(q); // keep the question so it can be sent again
      setAskError(e instanceof ApiError ? e.message : "Something went wrong while asking.");
    } finally {
      setAsking(null);
    }
  }

  function askAgain(question: string) {
    setDraft(question);
    go("review");
  }

  const nav: [string, View, boolean][] = [
    ["Ask", "review", view === "review" && !selectedId],
    ["History", "history", view === "history"],
    ["What the AI sees", "schema", view === "schema"],
  ];

  return (
    <div className="shell">
      <a className="skip" href="#main" onClick={(e) => { e.preventDefault(); work.current?.focus(); }}>Skip to content</a>
      <header className="rail">
        <a className="brand" href="#/"><Mark />VoxQuery</a>
        <nav aria-label="Main">
          {nav.map(([label, key, on]) => (
            <a key={key} href={key === "review" ? "#/" : `#/${key}`} aria-current={on ? "page" : undefined}>{label}</a>
          ))}
        </nav>
        <section className="rail-requests" aria-labelledby="rail-title">
          <h2 id="rail-title">Requests</h2>
          {loadError && <p className="rail-note">{loadError}</p>}
          {loaded && !loadError && requests.length === 0 && <p className="rail-note">Your questions and decisions are listed here.</p>}
          <ol>
            {requests.map((r) => (
              <li key={r.id}>
                <button className={`rail-item tone-${statusTone(r.status)}`} onClick={() => open(r.id)}
                  aria-current={r.id === selectedId && view === "review" ? "true" : undefined}>
                  <span className="rail-q">{r.question}</span>
                  <span className="rail-meta">
                    <span className="rail-status">{statusLabel(r)}</span>
                    <span>{clock(r.created_at)}</span>
                  </span>
                </button>
              </li>
            ))}
          </ol>
        </section>
        <Connection health={health} />
      </header>

      <main className="work" id="main" ref={work} tabIndex={-1}>
        {typeof health === "object" && !health.ok && (
          <div className="notice notice-stop" role="alert">
            <p><strong>Queries are blocked: the connection isn't confirmed read-only.</strong></p>
            {health.problems.length > 0 && <ul>{health.problems.map((x, i) => <li key={i}>{x}</li>)}</ul>}
          </div>
        )}
        {askError && !asking && view === "review" && (
          <div className="notice notice-stop notice-row" role="alert">
            <p><strong>Your question wasn't sent.</strong> {askError}</p>
            <button className="link" onClick={() => setAskError(null)}>Dismiss</button>
          </div>
        )}
        {asking && (view !== "review" || selectedId) && (
          <div className="notice notice-row" role="status">
            <Loader2 className="spin" size={16} aria-hidden />
            <p>Still writing SQL for “{asking}”. It opens when it's ready.</p>
          </div>
        )}

        {view === "review" && !selectedId && (asking
          ? <Writing question={asking} />
          : <Home draft={draft} setDraft={setDraft} onAsk={ask} schema={schema} requests={requests} numbers={numbers} onOpen={open} />)}
        {view === "review" && selectedId && (selected ? (
          <RequestView key={selected.id} req={selected} number={numbers[selected.id]} numbers={numbers}
            requests={requests} limits={limits} results={results[selected.id]} busy={!!asking}
            onUpdate={upsert} onOpen={open} onAskAgain={askAgain} onAskFresh={(q) => ask(q, true)}
            onResults={(id, res) => setResults((p) => ({ ...p, [id]: res }))} />
        ) : (
          <div className="notice notice-row">
            <p>{!loaded ? "Loading the request…" : loadError ?? "This request isn't in the history."}</p>
            {loaded && <a className="link" href="#/">Ask a question</a>}
          </div>
        ))}
        {view === "history" && <History requests={requests} numbers={numbers} onOpen={open} />}
        {view === "schema" && <SchemaView schema={schema} error={schemaError} />}
      </main>
    </div>
  );
}

function Connection({ health }: { health: HealthState }) {
  if (health === "checking") return <p className="conn">Checking BigQuery access…</p>;
  if (health === "unreachable") return <p className="conn conn-bad"><ShieldAlert size={18} aria-hidden /><span>Can't check access</span></p>;
  if (!health.ok) return <p className="conn conn-bad"><ShieldAlert size={18} aria-hidden /><span>Queries blocked</span></p>;
  return (
    <p className="conn" title={health.identity ?? undefined}>
      <ShieldCheck size={18} aria-hidden />
      <span>Read-only<span className="conn-id"> as {health.identity?.split("@")[0]}</span></span>
    </p>
  );
}

function Writing({ question }: { question: string }) {
  const [t, setT] = useState(0);
  useEffect(() => {
    const id = setInterval(() => setT((s) => s + 1), 1000);
    return () => clearInterval(id);
  }, []);
  return (
    <section className="request">
      <header className="req-head"><h1>{question}</h1></header>
      <Path steps={WRITING_STEPS} />
      <p className="lead" role="status">
        {t < 15 ? "The AI is writing SQL from the table descriptions. This usually takes 4 to 10 seconds."
          : "Taking longer than usual. If the main model is busy, a backup model can need a minute or more."}
      </p>
      <p className="fine num" aria-hidden>{t} s</p>
      <div className="skeleton" aria-hidden><span /><span /><span /><span /></div>
    </section>
  );
}
