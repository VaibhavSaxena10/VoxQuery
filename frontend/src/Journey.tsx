// A replay of one request on sample data. It never calls the server, so it works with BigQuery offline.
import { useRef, useState } from "react";
import gsap from "gsap";
import { useGSAP } from "@gsap/react";
import { ArrowCounterClockwise, ArrowLeft, ArrowRight, Check, LockKey } from "@phosphor-icons/react";
import { Reveal } from "./Reveal";
import { SqlPane } from "./SqlPane";
import { Street } from "./Street";

const SQL = `SELECT l.project_name, v.visit_date, v.status
FROM \`VoxQuery.site_visits\` AS v
JOIN \`VoxQuery.listings\` AS l ON l.property_id = v.property_id
WHERE v.customer_id = @id_1
  AND LOWER(l.city) = LOWER('Pune')
ORDER BY v.visit_date
LIMIT 100`;

const STEPS = [
  ["You ask", "A plain question, typed or spoken."],
  ["The ID is hidden", "The AI gets a placeholder. The real ID stays on this computer."],
  ["The AI writes SQL", "It works from table descriptions and never sees a row."],
  ["The SQL is checked", "The guard reads it, and BigQuery prices it without reading data."],
  ["You approve", "The explanation comes first. Your approval covers this exact SQL, once."],
  ["It runs, read only", "Results go to you. They are never stored or sent to the AI."],
];
const APPROVE = 4, RESULTS = 5;

const ROWS = [
  ["Sahyadri Greens", "14 Sep 2026", "completed"],
  ["Mula Riverside", "27 Sep 2026", "completed"],
  ["Baner Heights", "9 Oct 2026", "cancelled"],
];

export function Journey() {
  const [step, setStep] = useState(0);
  const [read, setRead] = useState(false);
  const [approved, setApproved] = useState(false);

  const panel = useRef<HTMLDivElement>(null);
  const heading = useRef<HTMLHeadingElement>(null);

  // What the auto is carrying, brought in piece by piece. After approval it waits for the rows to come back.
  useGSAP(() => {
    if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
    const delay = step === RESULTS && approved ? 2.6 : 0.15;
    const items = gsap.utils.toArray<HTMLElement>(".journey-view .sql-line, .journey-checks li, .journey-view tbody tr");
    gsap.from(".journey-view", { autoAlpha: 0, y: 16, duration: 0.6, delay, ease: "power4.out" });
    if (items.length) gsap.from(items, { opacity: 0, x: -12, duration: 0.5, delay: delay + 0.1, stagger: 0.09, ease: "power4.out" });
    if (step === 1) gsap.from(".journey-q .bar", { scaleX: 0, transformOrigin: "0% 50%", duration: 0.7, delay: 0.5, ease: "power4.out" });
  }, { scope: panel, dependencies: [step, approved], revertOnUpdate: true });

  function goTo(next: number) {
    setStep(next);
    heading.current?.focus({ preventScroll: true }); // the pressed button disappears
  }

  function restart() {
    setStep(0);
    setRead(false);
    setApproved(false);
  }

  return (
    <Reveal className="journey" labelledBy="journey-title">
      <header className="story-head">
        <h2 id="journey-title">Watch one question travel</h2>
        <p>Step through a request from question to answer. This replay uses sample data.</p>
      </header>
      <div className="journey-panel" ref={panel}>
        <Street step={step} approved={approved} />
        <ol className="journey-steps">
          {STEPS.map(([title], i) => {
            const past = i < step && (i !== APPROVE || approved);
            return (
              <li key={title}>
                <button aria-current={i === step ? "step" : undefined} className={past ? "is-past" : undefined} onClick={() => setStep(i)}>
                  <span className="journey-n" aria-hidden>{past ? <Check size={14} weight="bold" /> : i + 1}</span><span className="journey-t">{title}</span>
                </button>
              </li>
            );
          })}
        </ol>
        <div className="journey-stage">
          <div className="journey-say" role="status">
            <h3 ref={heading} tabIndex={-1}>{STEPS[step][0]}</h3>
            <p>{step === RESULTS && !approved ? "The gate stays down until a person approves." : STEPS[step][1]}</p>
          </div>
          <div className="journey-view" key={`${step}${approved}`}>
            {step === 0 && <p className="journey-q">Which site visits in Pune did CUS00123 book?</p>}
            {step === 1 && <p className="journey-q">Which site visits in Pune did <span className="bar">ID hidden</span> book?</p>}
            {step === 2 && <SqlPane value={SQL} sensitive={["site_visits"]} label="Sample SQL" />}
            {step === 3 && (
              <ul className="journey-checks">
                {["One SELECT and nothing else", "Only listed tables and columns", "Row limit is set", "Would scan 4.2 MB of the 200 MB cap"].map((c) => (
                  <li key={c}><Check size={20} weight="bold" aria-hidden />{c}</li>
                ))}
              </ul>
            )}
            {step === APPROVE && (
              <div className="decision">
                <p>Lists this customer's site visits in Pune, oldest first, with the project and what happened.</p>
                <label className="check">
                  <input type="checkbox" checked={read} onChange={(e) => setRead(e.target.checked)} />
                  <span>I read the explanation and it matches my question</span>
                </label>
                <div className="decision-actions">
                  <button className="btn btn-primary" disabled={!read} onClick={() => { setApproved(true); goTo(RESULTS); }}>Approve sample</button>
                </div>
              </div>
            )}
            {step === RESULTS && (approved ? (
              <div className="table-wrap">
                <table className="data">
                  <thead><tr><th>project_name</th><th>visit_date</th><th>status</th></tr></thead>
                  <tbody>{ROWS.map((r) => <tr key={r[0]}>{r.map((c) => <td key={c}>{c}</td>)}</tr>)}</tbody>
                </table>
              </div>
            ) : (
              <div className="journey-locked">
                <LockKey size={32} aria-hidden />
                <p>Nothing has run, because nobody approved it.</p>
                <button className="btn btn-primary" onClick={() => goTo(APPROVE)}>Go to approval</button>
              </div>
            ))}
          </div>
          <div className="journey-nav">
            <button className="btn btn-secondary" onClick={() => setStep(step - 1)} disabled={step === 0}><ArrowLeft size={20} aria-hidden />Back</button>
            {step === RESULTS
              ? <button className="btn btn-secondary" onClick={restart}><ArrowCounterClockwise size={20} aria-hidden />Start again</button>
              : <button className={`btn ${step === APPROVE ? "btn-secondary" : "btn-primary"}`} onClick={() => setStep(step + 1)}>Next<ArrowRight size={20} aria-hidden /></button>}
          </div>
        </div>
      </div>
    </Reveal>
  );
}
