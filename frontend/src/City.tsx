// The night city. Decorative: which buildings light up is a pattern, not a query result.
import { memo } from "react";

const HALF_W = 40, HALF_H = 20, SIZE = 11;
let seed = 7;
const random = () => (seed = (seed * 16807) % 2147483647) / 2147483647;

const roads: string[] = [];
const buildings: { x: number; y: number; h: number; delay: number; body: [string, string, string]; hits: boolean[] }[] = [];
for (let i = 0; i < SIZE; i++) {
  for (let j = 0; j < SIZE; j++) {
    const x = 430 + (i - j) * HALF_W, y = 150 + (i + j) * HALF_H;
    if (i % 4 === 3 || j % 4 === 3) {
      roads.push(`M${x} ${y - HALF_H}L${x + HALF_W} ${y}L${x} ${y + HALF_H}L${x - HALF_W} ${y}Z`);
      continue;
    }
    const k = buildings.length, h = 30 + Math.floor(random() * 5) * 14, w = HALF_W - 5, q = HALF_H - 2.5;
    buildings.push({
      x, y, h, delay: (i + j) * 22,
      body: [
        `M${x - w} ${y - h}L${x} ${y + q - h}V${y + q}L${x - w} ${y}Z`,
        `M${x + w} ${y - h}L${x} ${y + q - h}V${y + q}L${x + w} ${y}Z`,
        `M${x} ${y - q - h}L${x + w} ${y - h}L${x} ${y + q - h}L${x - w} ${y - h}Z`,
      ],
      hits: [14, 24, 10, 18].map((share, n) => ((k * 37 + n * 11) * (k + 3)) % 101 < share),
    });
  }
}

const Body = ({ d }: { d: [string, string, string] }) => (
  <><path className="wall-l" d={d[0]} /><path className="wall-r" d={d[1]} /><path className="roof" d={d[2]} /></>
);

export const City = memo(function City({ pattern }: { pattern: number }) {
  return (
    <svg className="city" viewBox="0 0 860 640" aria-hidden>
      <path className="road" d={roads.join("")} />
      {buildings.map((b, k) => (
        <g key={k} className={b.hits[pattern % 4] ? "tower is-hit" : "tower"} style={{ ["--d" as string]: `${b.delay}ms` }}>
          <Body d={b.body} />
          <g className="tower-up"><Body d={b.body} /></g>
          <g className="tower-pin">
            <path d={`M${b.x} ${b.y - b.h - 4}c-9-12-13-17-13-24a13 13 0 0 1 26 0c0 7-4 12-13 24Z`} />
            <circle cx={b.x} cy={b.y - b.h - 28} r="5" />
          </g>
        </g>
      ))}
    </svg>
  );
});
