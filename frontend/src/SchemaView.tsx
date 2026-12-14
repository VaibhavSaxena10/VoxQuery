import { EyeOff, ExternalLink } from "lucide-react";
import type { Schema } from "./api";

export function SchemaView({ schema, colors }: { schema: Schema | null; colors: Record<string, string> }) {
  if (!schema) return <p className="notice">Loading the catalog…</p>;
  const tables = Object.entries(schema.tables);
  const hidden = tables.reduce((n, [, t]) => n + t.hidden_columns.length, 0);

  return (
    <section className="schema">
      <h1 className="page-title">What the AI sees</h1>
      <p className="lede">
        This is everything the AI is given, plus your question. It never sees rows or results.
        {" "}{tables.length} tables are described here, and {hidden} columns are hidden from it entirely.
        Real table names, and any IDs, emails or phone numbers you type, are replaced before the question is sent.
      </p>
      <p>
        <a className="btn btn-secondary" href="/api/schema/prompt" target="_blank" rel="noreferrer">
          <ExternalLink size={15} aria-hidden />Open the exact text sent to the AI
        </a>
      </p>

      <div className="schema-grid">
        {tables.map(([name, t]) => (
          <section key={name} className="panel schema-table" aria-labelledby={`t-${name}`}>
            <h2 id={`t-${name}`} className="schema-name">
              <span className="swatch" style={{ background: colors[name] }} aria-hidden />
              {name}
              {t.sensitive && <span className="tag tag-warn">customer data · reason required</span>}
            </h2>
            <p className="small">{t.description}</p>
            <table className="data data-compact">
              <thead><tr><th>Column</th><th>Type</th><th>Meaning</th></tr></thead>
              <tbody>
                {t.columns.map((c) => (
                  <tr key={c.name}>
                    <td className="mono">{c.name}</td>
                    <td className="mono muted">{c.type}</td>
                    <td>
                      {c.description}
                      {c.values && <span className="values"> Values: {c.values.join(", ")}</span>}
                      {c.note && <span className="values"> {c.note}</span>}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
            {t.hidden_columns.length > 0 && (
              <p className="hidden-cols">
                <EyeOff size={14} aria-hidden /> Hidden from the AI: <span className="mono">{t.hidden_columns.join(", ")}</span>
              </p>
            )}
          </section>
        ))}
      </div>

      <section className="panel">
        <h2 className="label">Rules the AI must follow</h2>
        <ol className="rules">{schema.rules.map((r, i) => <li key={i}>{r}</li>)}</ol>
      </section>
    </section>
  );
}
