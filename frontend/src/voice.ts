// Voice input through the browser's own speech recognition (Chrome, Edge, Safari).
// The browser sends the audio to its vendor's speech service (Google in Chrome, Microsoft in Edge);
// VoxQuery only ever receives the text. Nothing is sent to VoxQuery's AI until the person presses Ask.
import { useCallback, useEffect, useRef, useState } from "react";

export type VoiceLang = "en-IN" | "hi-IN";
export const VOICE_LANGS: { code: VoiceLang; label: string; short: string }[] = [
  { code: "en-IN", label: "English (India)", short: "EN" },
  { code: "hi-IN", label: "हिन्दी (Hindi)", short: "हिं" },
];

// Minimal typing: the Web Speech API isn't in TypeScript's DOM library everywhere.
interface RecognitionResult { isFinal: boolean; 0: { transcript: string } }
interface RecognitionEvent { resultIndex: number; results: ArrayLike<RecognitionResult> }
interface RecognitionError { error: string }
interface Recognition {
  lang: string;
  interimResults: boolean;
  continuous: boolean;
  maxAlternatives: number;
  onresult: ((e: RecognitionEvent) => void) | null;
  onerror: ((e: RecognitionError) => void) | null;
  onend: (() => void) | null;
  start(): void;
  stop(): void;
  abort(): void;
}
type RecognitionCtor = new () => Recognition;

function recognitionCtor(): RecognitionCtor | null {
  const w = window as unknown as { SpeechRecognition?: RecognitionCtor; webkitSpeechRecognition?: RecognitionCtor };
  return w.SpeechRecognition ?? w.webkitSpeechRecognition ?? null;
}

const MESSAGES: Record<string, string> = {
  "not-allowed": "Microphone access is blocked. Allow it from the icon in the address bar, then try again.",
  "service-not-allowed": "This browser won't allow speech recognition here. Type the question instead.",
  "audio-capture": "No microphone found.",
  "network": "The browser's speech service couldn't be reached. It needs an internet connection.",
  "no-speech": "Didn't hear anything. Press the mic and speak your question.",
  "language-not-supported": "This browser can't recognise that language.",
};

/** Dictate into a text box. onFinal gets each finished phrase; interim shows words as they're heard. */
export function useDictation(lang: VoiceLang, onFinal: (text: string) => void) {
  const Ctor = recognitionCtor();
  const rec = useRef<Recognition | null>(null);
  const [listening, setListening] = useState(false);
  const [interim, setInterim] = useState("");
  const [error, setError] = useState<string | null>(null);
  const onFinalRef = useRef(onFinal);
  onFinalRef.current = onFinal;

  const stop = useCallback(() => rec.current?.stop(), []);

  const start = useCallback(() => {
    if (!Ctor || rec.current) return;
    const r = new Ctor();
    r.lang = lang;
    r.interimResults = true;
    r.continuous = false;          // stops by itself after a pause
    r.maxAlternatives = 1;
    r.onresult = (e) => {
      let live = "";
      for (let i = e.resultIndex; i < e.results.length; i++) {
        const res = e.results[i];
        if (res.isFinal) onFinalRef.current(res[0].transcript.trim());
        else live += res[0].transcript;
      }
      setInterim(live);
    };
    r.onerror = (e) => {
      if (e.error !== "aborted") setError(MESSAGES[e.error] ?? `Voice input stopped (${e.error}).`);
    };
    r.onend = () => {
      rec.current = null;
      setListening(false);
      setInterim("");
    };
    setError(null);
    rec.current = r;
    try {
      r.start();
      setListening(true);
    } catch {
      rec.current = null;
      setError("Couldn't start the microphone.");
    }
  }, [Ctor, lang]);

  // Stop listening if the component goes away or the language changes mid-sentence.
  useEffect(() => () => rec.current?.abort(), [lang]);

  return { supported: !!Ctor, listening, interim, error, start, stop, clearError: () => setError(null) };
}

export function savedVoiceLang(): VoiceLang {
  try {
    const v = localStorage.getItem("vq.voiceLang");
    if (v === "en-IN" || v === "hi-IN") return v;
  } catch { /* storage unavailable: use the default */ }
  return "en-IN";
}

export function saveVoiceLang(v: VoiceLang) {
  try { localStorage.setItem("vq.voiceLang", v); } catch { /* not important */ }
}
