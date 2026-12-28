import { useState } from "react";
import { ArrowSquareOut, Lock } from "@phosphor-icons/react";
import type { Schema } from "./api";
import { CustomerTag } from "./ui";

export function SchemaView({ schema, error }: { schema: Schema | null; error: string | null }) {
  const [picked, setPicked] = useState<string | null>(null);
  if (!schema) {
    return error
      ? <div className="notice notice-stop" role="alert"><p><strong>Couldn't load the table descriptions.</strong> {error}</p></div>
      : <p className="notice">Loading the table descriptions…</p>;
  }
  const names = Object.keys(schema.tables);
  const name = picked ?? names[0];
  const t = schema.tables[name];
  const hidden = Object.values(schema.tables).reduce((n, x) => n + x.hidden_columns.length, 0);

  return (
    <section className="page">
      <header className="page-head">
        <h1>What the AI sees</h1>
        <p>
          These descriptions of {names.length} tables, the rules below and your question. It gets no rows and no results,
          and {hidden} columns are left out of what it is told. IDs, emails and phone numbers you type are replaced before
          the question is sent.
        </p>
        <a className="btn btn-secondary" href="/api/schema/prompt" target="_blank" rel="noreferrer">
          Read the exact text<ArrowSquareOut size={16} aria-hidden /><span className="sr-only"> (opens in a new tab)</span>
        </a>
      </header>

      <div className="catalog">
        <nav className="catalog-nav" aria-label="Tables">
          <ul>
            {names.map((n) => (
              <li key={n}>
                <button aria-current={n === name ? "true" : undefined} onClick={() => setPicked(n)}>
                  <code>{n}</code>
                  {schema.tables[n].sensitive && <Lock size={14} role="img" aria-label="customer data" />}
                </button>
              </li>
            ))}
          </ul>
        </nav>
        <section className="catalog-table" aria-labelledby="table-title">
          <h2 id="table-title"><code>{name}</code>{t.sensitive && <CustomerTag>customer data, reason required</CustomerTag>}</h2>
          <p>{t.description}</p>
          <table className="data columns">
            <thead><tr><th>Column</th><th>Type</th><th>Meaning</th></tr></thead>
            <tbody>
              {t.columns.map((c) => (
                <tr key={c.name}>
                  <td><code>{c.name}</code></td>
                  <td className="col-type"><code>{c.type}</code></td>
                  <td>
                    {c.description}
                    {c.values && <span className="col-note">One of: {c.values.join(", ")}</span>}
                    {c.note && <span className="col-note">{c.note}</span>}
                  </td>
                </tr>
              ))}
              {t.hidden_columns.map((c) => (
                <tr key={c} className="is-hidden">
                  <td><code>{c}</code></td>
                  <td colSpan={2}><span className="bar bar-row">hidden from the AI</span></td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
      </div>

      <section className="rules">
        <h2>Rules the AI must follow</h2>
        <ol>{schema.rules.map((r, i) => <li key={i}>{r}</li>)}</ol>
      </section>
    </section>
  );
}
