import { useRef, useState, type ReactNode } from "react";
import { ArrowRight, Microphone, Stop } from "@phosphor-icons/react";
import type { Req, Schema } from "./api";
import { clock, statusLabel, vq } from "./format";
import { City } from "./City";
import { Journey } from "./Journey";
import { Boundary, BreakIt, Built, Closing, Tagline } from "./Story";
import { VOICE_LANGS, saveVoiceLang, savedVoiceLang, useDictation, type VoiceLang } from "./voice";

// Focusing the box on a phone would open the on-screen keyboard over the page.
const HAS_KEYBOARD = window.matchMedia("(hover: hover)").matches;

export function Home({ draft, setDraft, onAsk, schema, requests, numbers, onOpen, setup }: {
  draft: string;
  setDraft: (f: string | ((d: string) => string)) => void;
  onAsk: (question: string) => void;
  schema: Schema | null;
  requests: Req[];
  numbers: Record<string, number>;
  onOpen: (id: string) => void;
  setup: ReactNode; // shown while BigQuery isn't connected
}) {
  const box = useRef<HTMLTextAreaElement>(null);
  const [hovered, setHovered] = useState<number | null>(null);
  const words = draft.trim() ? draft.trim().split(/\s+/).length : 0;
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
      <section className="hero" aria-labelledby="ask-title">
        <City pattern={hovered ?? words % 4} />
        <div className="hero-copy">
        <h1 id="ask-title">Every home <br />is a question.</h1>
        <p className="hero-sub">Ask the property data in English or Hindi. The AI writes the SQL, and nothing runs until you approve it.</p>

        <form className="composer" onSubmit={(e) => { e.preventDefault(); submit(); }}>
          <div className="composer-in">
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
                  {voice.listening ? <Stop size={20} weight="fill" aria-hidden /> : <Microphone size={20} aria-hidden />}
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
              Ask<ArrowRight size={20} aria-hidden />
            </button>
          </div>
          </div>
        </form>
        {voice.listening && (
          <p className="hero-note">Your browser's speech service (Google in Chrome, Microsoft in Edge) turns the audio into text. Check it, then press Ask.</p>
        )}
        {voice.error && !voice.listening && (
          <div className="notice notice-stop notice-row" role="alert">
            <p>{voice.error}</p>
            <button type="button" className="link" onClick={voice.clearError}>Dismiss</button>
          </div>
        )}
        {schema && (
          <ul className="hero-examples" aria-label="Example questions">
            {schema.examples.slice(0, 4).map((x, i) => (
              <li key={x.question}>
                <button onClick={() => { setDraft(x.question); box.current?.focus(); }}
                  onMouseEnter={() => setHovered(i)} onMouseLeave={() => setHovered(null)}
                  onFocus={() => setHovered(i)} onBlur={() => setHovered(null)}>{x.question}</button>
              </li>
            ))}
          </ul>
        )}
        {setup}
        </div>
      </section>

      {waiting.length > 0 && (
        <section aria-labelledby="waiting-title">
          <h2 id="waiting-title">Waiting for you</h2>
          <ul className="picks picks-wide">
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

      {schema && (
        <>
          <Journey />
          <BreakIt />
          <Boundary schema={schema} />
          <Tagline />
          <Built schema={schema} />
          <Closing onAsk={() => {
            const calm = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
            box.current?.focus({ preventScroll: true });
            box.current?.scrollIntoView({ behavior: calm ? "auto" : "smooth", block: "center" });
          }} />
        </>
      )}
    </div>
  );
}
