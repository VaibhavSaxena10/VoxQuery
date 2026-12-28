// The story under the question box: what makes the tool safe, how it is built and what it can't do yet.
import { useEffect, useMemo, useRef, useState, type FormEvent } from "react";
import { ArrowUp, CheckCircle, EyeSlash, Prohibit } from "@phosphor-icons/react";
import { api, ApiError, type Schema, type TryResult } from "./api";
import { Reveal } from "./Reveal";
import { Busy, Redacted } from "./ui";

const TRIES = ["DROP TABLE listings", "SELECT * FROM customers", "Visits booked by CUS00123"];

/** Runs the server's real guard and redactor. Nothing is sent to the AI, run or stored. */
export function BreakIt() {
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [out, setOut] = useState<TryResult | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function run(value: string) {
    if (!value.trim() || busy) return;
    setBusy(true);
    setError(null);
    setOut(null);
    try {
      setOut(await api.tryIt(value));
    } catch (e) {
      setError(e instanceof ApiError && [404, 405].includes(e.status)
        ? "The server is running an older version. Restart python -m app, then try again."
        : e instanceof Error ? e.message : "The check didn't finish.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <Reveal className="break" labelledBy="break-title">
      <header className="story-head">
        <h2 id="break-title">Try to break it</h2>
        <p>Write harmful SQL or type a customer ID. This runs the same checks as a real request, and nothing is run or saved.</p>
      </header>
      <div className="break-panel">
        <form onSubmit={(e: FormEvent) => { e.preventDefault(); run(text); }}>
          <label className="sr-only" htmlFor="break-input">SQL or a question to test</label>
          <input id="break-input" value={text} maxLength={2000} spellCheck={false} autoComplete="off"
            placeholder="DELETE FROM customers" onChange={(e) => setText(e.target.value)} />
          <button className="btn btn-primary" disabled={!text.trim() || busy}>{busy && <Busy />}Test it</button>
        </form>
        <div className="break-tries">
          {TRIES.map((t) => <button key={t} type="button" onClick={() => { setText(t); run(t); }}><code>{t}</code></button>)}
        </div>
        <div className="break-out" role="status">
          {error && <p className="verdict verdict-no">{error}</p>}
          {!error && !out && <p className="fine">{busy ? "Checking" : "The verdict appears here."}</p>}
          {out?.kind === "sql" && !out.ok && (
            <div className="verdict verdict-no"><Prohibit size={24} aria-hidden /><div><strong>Refused by the SQL guard</strong><ul>{out.problems.map((p) => <li key={p}>{p}</li>)}</ul></div></div>
          )}
          {out?.kind === "sql" && out.ok && (
            <div className="verdict verdict-ok"><CheckCircle size={24} aria-hidden /><div><strong>Allowed, and it would still need your approval</strong>{out.notes.length > 0 && <p>{out.notes.join(". ")}</p>}</div></div>
          )}
          {out?.kind === "question" && (
            <div className="verdict verdict-ok"><EyeSlash size={24} aria-hidden /><div><strong>{out.hidden ? "The AI would read this" : "Nothing to hide, so the AI would read it as typed"}</strong><p><Redacted text={out.redacted} /></p></div></div>
          )}
        </div>
      </div>
    </Reveal>
  );
}

/** What the AI gets, what it never gets, and the person in between. Counts come from the live catalog. */
export function Boundary({ schema }: { schema: Schema }) {
  const { tables, columns, hidden } = useMemo(() => {
    const all = Object.values(schema.tables);
    return {
      tables: all.length,
      columns: all.reduce((n, t) => n + t.columns.length, 0),
      hidden: all.flatMap((t) => t.hidden_columns),
    };
  }, [schema]);

  return (
    <Reveal className="boundary" labelledBy="boundary-title">
      <h2 id="boundary-title">Who sees what</h2>
      <div className="boundary-grid">
        <div className="side-ai">
          <h3>The AI gets</h3>
          <ul>
            <li>Descriptions of {tables} tables and {columns} columns</li>
            <li>Your question, for example “visits booked by <span className="bar">ID hidden</span>”</li>
          </ul>
          <a className="link" href="#/schema">See everything the AI gets</a>
        </div>
        <div className="side-you">
          <h3>You approve</h3>
          <p>You read the explanation, the warnings and the cost. Your approval covers that exact SQL, once.</p>
        </div>
        <div className="side-data">
          <h3>The AI never gets</h3>
          <ul>
            <li>Rows from any table, or the results you see</li>
            <li>
              {hidden.length} hidden columns:{" "}
              {hidden.map((h, i) => <span key={`${h}${i}`}>{i > 0 && ", "}<code>{h}</code></span>)}
            </li>
          </ul>
        </div>
      </div>
    </Reveal>
  );
}

const TAGLINE = ["The AI never sees a row.", "You see every query", "before it touches your data."];

/** Each word turns from muted to full colour as it crosses a line in the lower part of the screen. */
export function Tagline() {
  const ref = useRef<HTMLParagraphElement>(null);
  useEffect(() => {
    const words = [...(ref.current?.querySelectorAll("span[data-w]") ?? [])] as HTMLElement[];
    const timers: number[] = [];
    const io = new IntersectionObserver((entries) => {
      // Words on one line cross together, so they are stepped in reading order.
      entries.filter((e) => e.isIntersecting).forEach((e, i) => {
        io.unobserve(e.target);
        timers.push(window.setTimeout(() => e.target.classList.add("is-on"), i * 60));
      });
    }, { rootMargin: "0px 0px -25% 0px" });
    words.forEach((w) => io.observe(w));
    return () => { io.disconnect(); timers.forEach(clearTimeout); };
  }, []);
  return (
    <section className="tagline" aria-label="What VoxQuery promises">
      <p ref={ref}>
        {TAGLINE.map((line) => (
          <span key={line} className="tagline-line">{line.split(" ").map((w, i) => <span key={i} data-w>{w} </span>)}</span>
        ))}
      </p>
    </section>
  );
}

const PARTS: [string, string, string][] = [
  ["Screen", "React and TypeScript", "The explanation comes before the SQL, so someone who can't read SQL can still judge the query."],
  ["Redactor", "Python", "Swaps IDs, emails and phone numbers for placeholders. The real values join as query parameters at run time and are never pasted into the SQL."],
  ["Orchestrator", "Small model", "Sorts each question. Simple ones go to a small model and hard ones to a large model. If the small model's SQL fails a check, the large model takes over."],
  ["AI model", "OpenRouter", "Gets descriptions of the tables and nothing else. If the main model is busy, a backup model takes over."],
  ["SQL guard", "sqlglot", "Parses the SQL into a tree, so tricks with spacing or comments don't get through. One SELECT, listed tables and columns only."],
  ["Approval", "FastAPI", "Tied to a fingerprint of the SQL you reviewed. It works once, so what you approved is what runs."],
  ["Database", "BigQuery", "A dry run prices the query first. The account can only read, and a cap stops anything too expensive."],
  ["Audit log", "SQLite", "Keeps the question, every AI call and check, the SQL and the decision. It never keeps results."],
];

export function Built({ schema }: { schema: Schema }) {
  const [at, setAt] = useState(4);
  const hidden = Object.values(schema.tables).reduce((n, t) => n + t.hidden_columns.length, 0);
  return (
    <Reveal className="built" labelledBy="built-title">
      <header className="story-head">
        <h2 id="built-title">How it is built</h2>
        <p>Pick a part to see the decision behind it.</p>
      </header>
      <div className="built-parts" role="group" aria-label="Parts of the system, in the order a request meets them">
        {PARTS.map(([name, tech], i) => (
          <button key={name} aria-pressed={i === at} onClick={() => setAt(i)}><strong>{name}</strong><span>{tech}</span></button>
        ))}
      </div>
      <p className="built-why" role="status" key={at}>{PARTS[at][2]}</p>
      <dl className="proof">
        <div><dt>automated tests, including privacy checks</dt><dd>231</dd></div>
        <div><dt>test questions with known correct SQL</dt><dd>14</dd></div>
        <div><dt>columns the AI is never told about</dt><dd>{hidden}</dd></div>
      </dl>
    </Reveal>
  );
}

export function Closing({ onAsk }: { onAsk: () => void }) {
  return (
    <Reveal className="closing" labelledBy="closing-title">
      <div>
        <h2 id="closing-title">What it can't do yet</h2>
        <ul>
          <li><strong>No login.</strong> It runs on one computer, for one person. Accounts and roles come next.</li>
          <li><strong>No charts.</strong> Results are a table and a CSV file.</li>
          <li><strong>It can misread a question.</strong> That is why the explanation comes first and a person approves.</li>
        </ul>
      </div>
      <div className="closing-ask">
        <p>Nothing runs until you approve it.</p>
        <button className="btn btn-primary" onClick={onAsk}><ArrowUp size={20} aria-hidden />Ask a question</button>
      </div>
    </Reveal>
  );
}
