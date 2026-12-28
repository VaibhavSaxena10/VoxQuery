import { useMemo, useRef, useState } from "react";
import { ArrowRight, Mic, Square } from "lucide-react";
import type { Req, Schema } from "./api";
import { clock, statusLabel, vq } from "./format";
import { VOICE_LANGS, saveVoiceLang, savedVoiceLang, useDictation, type VoiceLang } from "./voice";

// Focusing the box on a phone would open the on-screen keyboard over the page.
const HAS_KEYBOARD = window.matchMedia("(hover: hover)").matches;

export function Home({ draft, setDraft, onAsk, schema, requests, numbers, onOpen }: {
  draft: string;
  setDraft: (f: string | ((d: string) => string)) => void;
  onAsk: (question: string) => void;
  schema: Schema | null;
  requests: Req[];
  numbers: Record<string, number>;
  onOpen: (id: string) => void;
}) {
  const box = useRef<HTMLTextAreaElement>(null);
  const waiting = requests.filter((r) => r.status === "pending_review" || r.status === "needs_clarification");

  // Voice: the transcript is typed into the box; the person checks it and presses Ask themselves.
  const [lang, setLang] = useState<VoiceLang>(savedVoiceLang);
  const voice = useDictation(lang, (text) => {
    if (!text) return;
    setDraft((d) => (d.trim() ? d.trimEnd() + " " : "") + text);
    requestAnimationFrame(() => box.current?.focus());
  });
  const langInfo = VOICE_LANGS.find((l) => l.code === lang) ?? VOICE_LANGS[0];

  function submit() {
    voice.stop();
    onAsk(draft);
  }

  return (
    <div className="home">
      <section className="ask-board" aria-labelledby="ask-title">
        <h1 id="ask-title">Ask about the property data</h1>
        <p className="ask-sub">The AI writes the SQL. Nothing runs until you approve it.</p>

        <form className="composer" onSubmit={(e) => { e.preventDefault(); submit(); }}>
          <label htmlFor="question" className="sr-only">Your question, in English or Hindi</label>
          <textarea id="question" ref={box} rows={2} value={draft} maxLength={2000} autoFocus={HAS_KEYBOARD}
            placeholder="3 BHK flats for sale in Pune under 1.5 crore"
            onChange={(e) => setDraft(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) { e.preventDefault(); submit(); }
            }} />
          {voice.listening && (
            <p className="heard" role="status">
              <span className="heard-dot" aria-hidden />
              {voice.interim || `Listening in ${langInfo.label}. It stops after a pause.`}
            </p>
          )}
          <div className="composer-bar">
            {voice.supported && (
              <>
                <button type="button" className={`btn btn-secondary${voice.listening ? " is-listening" : ""}`}
                  onClick={voice.listening ? voice.stop : voice.start} aria-pressed={voice.listening}>
                  {voice.listening ? <Square size={16} aria-hidden /> : <Mic size={18} aria-hidden />}
                  {voice.listening ? "Stop" : "Speak"}
                </button>
                <div className="seg" role="group" aria-label="Speech language">
                  {VOICE_LANGS.map((l) => (
                    <button key={l.code} type="button" aria-pressed={l.code === lang} disabled={voice.listening}
                      aria-label={l.label} lang={l.code.slice(0, 2)}
                      onClick={() => { setLang(l.code); saveVoiceLang(l.code); }}>
                      {l.code === "hi-IN" ? "हिन्दी" : "English"}
                    </button>
                  ))}
                </div>
              </>
            )}
            <button type="submit" className="btn btn-primary composer-go" disabled={!draft.trim()}>
              Ask<ArrowRight size={18} aria-hidden />
            </button>
          </div>
        </form>
        {voice.listening && (
          <p className="ask-note">Your browser's speech service (Google in Chrome, Microsoft in Edge) turns the audio into text. Check it, then press Ask.</p>
        )}
        {voice.error && !voice.listening && (
          <div className="notice notice-stop notice-row" role="alert">
            <p>{voice.error}</p>
            <button type="button" className="link" onClick={voice.clearError}>Dismiss</button>
          </div>
        )}
      </section>

      <div className={`home-lists${waiting.length ? " has-waiting" : ""}`}>
        {waiting.length > 0 && (
          <section aria-labelledby="waiting-title">
            <h2 id="waiting-title">Waiting for you</h2>
            <ul className="picks">
              {waiting.slice(0, 4).map((r) => (
                <li key={r.id}>
                  <button onClick={() => onOpen(r.id)}>
                    <span className="pick-text">{r.question}</span>
                    <span className="pick-meta">
                      <span className="turn-dot" aria-hidden />{statusLabel(r)}, {vq(numbers[r.id])}, {clock(r.created_at)}
                    </span>
                  </button>
                </li>
              ))}
            </ul>
          </section>
        )}
        {schema && schema.examples.length > 0 && (
          <section aria-labelledby="examples-title">
            <h2 id="examples-title">Questions it can answer</h2>
            <ul className={`picks${waiting.length ? "" : " picks-wide"}`}>
              {schema.examples.slice(0, 4).map((x) => (
                <li key={x.question}>
                  <button onClick={() => { setDraft(x.question); box.current?.focus(); }}>
                    <span className="pick-text">{x.question}</span>
                  </button>
                </li>
              ))}
            </ul>
          </section>
        )}
      </div>

      {schema && <Boundary schema={schema} />}
    </div>
  );
}

/** What the AI gets, what it never gets, and the person in between. Counts come from the live catalog. */
function Boundary({ schema }: { schema: Schema }) {
  const { tables, columns, hidden } = useMemo(() => {
    const all = Object.values(schema.tables);
    return {
      tables: all.length,
      columns: all.reduce((n, t) => n + t.columns.length, 0),
      hidden: all.flatMap((t) => t.hidden_columns),
    };
  }, [schema]);

  return (
    <section className="boundary" aria-labelledby="boundary-title">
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
    </section>
  );
}
