// SQL with highlighting. Editable mode lays a transparent textarea over the coloured text,
// so it stays an ordinary, accessible text box.
import { Fragment, useMemo, type ReactNode } from "react";

const KEYWORDS = new Set(("select from where and or not in is null as on join left right full inner outer cross group by order having limit " +
  "offset with union all distinct case when then else end between like exists asc desc interval over partition qualify unnest using true false " +
  "extract cast safe_cast rows range preceding following current row window").split(" "));

const TOKEN = /(--[^\n]*|\/\*[\s\S]*?\*\/)|('(?:[^'\\\n]|\\.)*'|"(?:[^"\\\n]|\\.)*")|(`[^`\n]*`)|(@\w+)|(\b\d+(?:\.\d+)?\b)|([A-Za-z_]\w*)/g;

function colour(line: string, sensitive: string[]): ReactNode[] {
  const out: ReactNode[] = [];
  let last = 0;
  for (const m of line.matchAll(TOKEN)) {
    const [text, comment, string, table, param, number, word] = m;
    if (m.index! > last) out.push(line.slice(last, m.index));
    last = m.index! + text.length;
    const cls = comment ? "c" : string ? "s" : param ? "p" : number ? "n"
      : table ? (sensitive.includes(text.slice(1, -1).split(".").pop() ?? "") ? "x" : "t")
      : word && KEYWORDS.has(word.toLowerCase()) ? "k" : "";
    out.push(cls ? <span key={m.index} className={`sql-${cls}`}>{text}</span> : text);
  }
  out.push(line.slice(last));
  return out;
}

export function SqlPane({ value, onChange, original, sensitive = [], id, label }: {
  value: string;
  onChange?: (v: string) => void;
  original?: string; // lines that differ from this are marked as changed
  sensitive?: string[];
  id?: string;
  label: string;
}) {
  const lines = (onChange ? value : value.trimEnd()).split("\n");
  const known = useMemo(() => (original === undefined ? null : new Set(original.split("\n").map((l) => l.trimEnd()))), [original]);
  const changed = (l: string) => !!known && l.trim() !== "" && !known.has(l.trimEnd());

  return (
    <div className="sql" {...(onChange ? {} : { tabIndex: 0, role: "region", "aria-label": label })}>
      <div className="sql-gutter" aria-hidden>
        {lines.map((l, i) => <span key={i} className={changed(l) ? "is-changed" : undefined}>{i + 1}</span>)}
      </div>
      <div className="sql-stack">
        <pre aria-hidden={onChange ? true : undefined}>
          {lines.map((l, i) => (
            <Fragment key={i}>
              <span className={changed(l) ? "sql-line is-changed" : "sql-line"}>{colour(l, sensitive)}{"\n"}</span>
            </Fragment>
          ))}
        </pre>
        {onChange && (
          <textarea id={id} aria-label={label} value={value} onChange={(e) => onChange(e.target.value)}
            spellCheck={false} autoCapitalize="off" autoCorrect="off" wrap="off" />
        )}
      </div>
    </div>
  );
}
