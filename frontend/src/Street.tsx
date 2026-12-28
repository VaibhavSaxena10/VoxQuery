// The street in the replay: an auto rickshaw carries the question between the AI, this computer and BigQuery.
// Decorative. The words beside it say the same thing, so it is hidden from screen readers.
import { useRef } from "react";
import gsap from "gsap";
import { useGSAP } from "@gsap/react";

gsap.registerPlugin(useGSAP);

export const WORLD = 1160;
const AI = 190, PC = 500, GATE = 735, BQ = 1010;

type Tone = "plain" | "hidden" | "act" | "done";
type Place = "ai" | "pc" | "bq";
const STOPS: { x: number; tag: string; tone: Tone; at: Place }[] = [
  { x: PC, tag: "CUS00123", tone: "plain", at: "pc" },
  { x: PC, tag: "ID hidden", tone: "hidden", at: "pc" },
  { x: AI, tag: "SQL", tone: "plain", at: "ai" },
  { x: PC, tag: "Checked", tone: "done", at: "pc" },
  { x: GATE, tag: "Waiting for you", tone: "act", at: "pc" },
  { x: GATE, tag: "Not approved", tone: "act", at: "pc" },
];

const windows = (x: number, y: number, cols: number, rows: number, dx = 22, dy = 24) =>
  Array.from({ length: cols * rows }, (_, i) => (
    <rect key={i} x={x + (i % cols) * dx} y={y + Math.floor(i / cols) * dy} width="10" height="13" />
  ));

const SKYLINE = Array.from({ length: 26 }, (_, i) => ({ x: -420 + i * 78, w: 62, h: 52 + ((i * 37) % 5) * 19 }));

/** Plays the move to `step`, then fades in whatever `[data-show]` items the panel holds. */
export function Street({ step, approved }: { step: number; approved: boolean }) {
  const box = useRef<HTMLDivElement>(null);
  const tl = useRef<gsap.core.Timeline | null>(null);
  const carX = useRef(PC);

  useGSAP((_, contextSafe) => {
    const camera = () => {
      const w = box.current?.clientWidth ?? WORLD;
      const x = w >= WORLD ? (w - WORLD) / 2 : gsap.utils.clamp(w - WORLD, 0, w / 2 - carX.current);
      gsap.set(".street-world", { x });
    };
    gsap.set(".street-car", { x: PC });
    gsap.set(".street-tag", { x: PC, xPercent: -50, transformOrigin: "50% 100%" });
    gsap.set(".street-arm", { transformOrigin: "100% 50%" });
    gsap.set(".street-flip", { transformOrigin: "50% 50%" });
    gsap.set(".street-wheel", { transformOrigin: "50% 50%" });
    camera();
    const ro = new ResizeObserver(contextSafe!(camera));
    ro.observe(box.current!);
    return () => ro.disconnect();
  }, { scope: box });

  useGSAP(() => {
    tl.current?.kill();
    const t = gsap.timeline({ defaults: { ease: "power4.out", duration: 0.5 } });
    tl.current = t;
    const tag = box.current!.querySelector<HTMLElement>(".street-tag")!;
    const width = () => box.current?.clientWidth ?? WORLD;
    let from = carX.current;

    const say = (text: string, tone: Tone) => {
      t.to(tag, { scale: 0.7, autoAlpha: 0, duration: 0.12 })
        .call(() => { tag.textContent = text; tag.dataset.tone = tone; })
        .to(tag, { scale: 1, autoAlpha: 1, duration: 0.4 });
    };
    const light = (place: Place) => {
      for (const p of ["ai", "pc", "bq"]) t.to(`.lit-${p}`, { opacity: p === place ? 1 : 0.14 }, "<");
    };
    const drive = (to: number) => {
      const start = from, far = Math.abs(to - start);
      if (far < 2) return;
      const move = { duration: gsap.utils.clamp(0.6, 1.4, far / 300), ease: "power2.inOut" };
      t.to(".street-flip", { scaleX: to < start ? -1 : 1, duration: 0.2 })
        .to([".street-car", tag], { x: to, ...move, onUpdate: () => { carX.current = Number(gsap.getProperty(".street-car", "x")); } }, ">")
        .to(".street-wheel", { rotation: `+=${far * 5}`, ...move }, "<")
        .to(".street-body", { y: -2, duration: move.duration / 8, repeat: 7, yoyo: true, ease: "sine.inOut" }, "<")
        .to(".street-world", { x: () => { const w = width(); return w >= WORLD ? (w - WORLD) / 2 : gsap.utils.clamp(w - WORLD, 0, w / 2 - to); }, ...move }, "<");
      from = to;
    };

    const ran = step === 5 && approved;
    if (!ran) t.to(".street-arm", { rotation: 0 }, 0);
    if (ran) {
      drive(GATE);
      say("Approved", "done");
      t.to(".street-arm", { rotation: 78, duration: 0.6 }, "<");
      drive(BQ);
      light("bq");
      say("3 rows", "done");
      drive(PC);
      light("pc");
    } else {
      const stop = STOPS[step];
      drive(stop.x);
      say(stop.tag, stop.tone);
      light(stop.at);
      if (step === 5) t.fromTo(".street-arm", { rotation: 5 }, { rotation: 0, duration: 0.9, ease: "elastic.out(1, 0.25)", immediateRender: false });
    }
    if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) t.progress(1);
  }, { scope: box, dependencies: [step, approved] });

  return (
    <div className="street" ref={box} aria-hidden>
      <div className="street-world">
        <svg viewBox={`0 0 ${WORLD} 300`} width={WORLD} height="300">
          <g className="street-far">{SKYLINE.map((b) => <rect key={b.x} x={b.x} y={232 - b.h} width={b.w} height={b.h} />)}</g>

          {/* AI model */}
          <path className="line" d="M190 40V72" /><circle className="lamp" cx="190" cy="38" r="5" />
          <path className="front" d="M132 72H232V232H132Z" /><path className="side" d="M232 72 252 84V232H232Z" /><path className="top" d="M126 64H238V74H126Z" />
          <g className="pane">{windows(148, 92, 4, 5)}</g><g className="lit lit-ai">{windows(148, 92, 4, 5)}</g>

          {/* This computer */}
          <path className="top" d="M422 132 500 84 578 132Z" /><path className="front" d="M434 132H566V232H434Z" />
          <rect className="pane" x="456" y="148" width="88" height="56" rx="4" /><rect className="lit lit-pc" x="456" y="148" width="88" height="56" rx="4" />
          <path className="line" d="M468 164H512M468 176H530M468 188H496" />

          {/* BigQuery */}
          {[176, 124, 72].map((y) => (
            <g key={y}>
              <path className="front" d={`M940 ${y}V${y + 44}A70 14 0 0 0 1080 ${y + 44}V${y}Z`} /><ellipse className="top" cx="1010" cy={y} rx="70" ry="14" />
              <g className="pane">{windows(960, y + 24, 5, 1)}</g><g className="lit lit-bq">{windows(960, y + 24, 5, 1)}</g>
            </g>
          ))}

          <path className="tar" d="M-500 232H1660V266H-500Z" /><path className="dash" d="M-500 249H1660" />

          <g transform="translate(0 254)">
            <g className="street-car">
              <g className="street-flip">
                <g className="street-body">
                  <g transform="translate(-60 -306)">
                    <path d="M4 244Q4 226 22 226H74Q84 226 90 238L100 262H92L80 240H16V288H4Z" fill="#ffc20e" />
                    <path d="M80 240 92 264" stroke="#f4f6f1" strokeWidth="4" />
                    <path d="M4 266H40V282H66V264H100Q116 268 116 290H4Z" fill="#2f7f63" />
                    <path d="M16 244h20v22H16Z" fill="#131209" /><path d="M44 262h14v20H44Z" fill="#131209" />
                    <circle cx="66" cy="250" r="7" fill="#8a6038" /><path d="M58 280V264Q60 258 68 258 76 258 76 268V280Z" fill="#f4f6f1" />
                    <circle cx="112" cy="274" r="5" fill="#fff" />
                  </g>
                </g>
                {[[-38, -10, 11], [44, -9, 9]].map(([x, y, r]) => (
                  <g key={x} className="street-wheel"><circle cx={x} cy={y} r={r} fill="#131209" stroke="#f4f6f1" strokeWidth="3" /><path d={`M${x - r + 3} ${y}h${2 * r - 6}M${x} ${y - r + 3}v${2 * r - 6}`} stroke="#b0bab3" strokeWidth="2" /></g>
                ))}
              </g>
            </g>
          </g>

          {/* The gate: down until a person approves */}
          <path className="booth" d="M880 168H916V254H880Z" /><path className="booth-roof" d="M874 160H922V170H874Z" /><rect className="booth-glass" x="887" y="180" width="22" height="24" rx="2" />
          <g className="street-arm"><rect x="800" y="212" width="90" height="9" rx="4" fill="#ffc20e" /><path d="M816 212h12v9h-12ZM842 212h12v9h-12ZM868 212h12v9h-12Z" fill="#131209" /></g>

          <g className="names"><text x="190" y="290">AI model</text><text x="500" y="290">Your computer</text><text x="880" y="290">Your approval</text><text x="1010" y="290">BigQuery</text></g>
        </svg>
        <span className="street-tag" />
      </div>
    </div>
  );
}
