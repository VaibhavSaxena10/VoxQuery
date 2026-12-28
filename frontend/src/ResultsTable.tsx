import { useMemo, useState } from "react";
import { ArrowDown, ArrowUp } from "@phosphor-icons/react";
import type { Results } from "./api";

const NUMERIC = new Set(["INTEGER", "INT64", "FLOAT", "FLOAT64", "NUMERIC", "BIGNUMERIC"]);

function show(v: unknown, numeric: boolean): string {
  if (v == null) return "—";
  if (numeric && typeof v === "number") {
    return Number.isInteger(v) ? v.toLocaleString("en-IN") : v.toLocaleString("en-IN", { maximumFractionDigits: 2 });
  }
  if (typeof v === "boolean") return v ? "yes" : "no";
  if (typeof v === "object") return JSON.stringify(v);
  return String(v);
}

export function ResultsTable({ results }: { results: Results }) {
  const [sort, setSort] = useState<{ col: number; dir: 1 | -1 } | null>(null);

  const rows = useMemo(() => {
    if (!sort) return results.rows;
    const { col, dir } = sort;
    return [...results.rows].sort((a, b) => {
      const x = a[col], y = b[col];
      if (x == null) return 1;
      if (y == null) return -1;
      if (typeof x === "number" && typeof y === "number") return (x - y) * dir;
      return String(x).localeCompare(String(y), "en-IN", { numeric: true }) * dir;
    });
  }, [results.rows, sort]);

  if (results.rows.length === 0) {
    return <p className="notice">The query ran and matched no rows. Ask again with a wider filter.</p>;
  }

  return (
    <div className="table-wrap" tabIndex={0} role="region" aria-label="Results table">
      <table className="data">
        <thead>
          <tr>
            {results.columns.map((c, i) => {
              const numeric = NUMERIC.has(c.type);
              const active = sort?.col === i;
              return (
                <th key={c.name} className={numeric ? "n" : undefined}
                  aria-sort={active ? (sort!.dir === 1 ? "ascending" : "descending") : "none"}>
                  <button onClick={() => setSort(active && sort!.dir === -1 ? null : { col: i, dir: active ? -1 : 1 })}>
                    {c.name}
                    {active && (sort!.dir === 1 ? <ArrowUp size={12} weight="bold" aria-hidden /> : <ArrowDown size={12} weight="bold" aria-hidden />)}
                  </button>
                </th>
              );
            })}
          </tr>
        </thead>
        <tbody>
          {rows.map((r, ri) => (
            <tr key={ri}>
              {r.map((v, ci) => {
                const numeric = NUMERIC.has(results.columns[ci].type);
                return <td key={ci} className={numeric ? "n" : undefined}>{show(v, numeric)}</td>;
              })}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
