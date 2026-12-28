// Small shared pieces: status badge, table names, redaction bars, error notices.
import { Lock } from "@phosphor-icons/react";
import type { Req } from "./api";
import { statusLabel, statusTone } from "./format";

export function Mark() {
  return (
    <svg className="mark" viewBox="0 0 32 32" aria-hidden>
      <rect width="32" height="32" rx="6" className="mark-bg" />
      <path d="M7 9h4l5 12 5-12h4l-7 16h-4z" className="mark-v" />
    </svg>
  );
}

/** Work in progress inside a button or a line of text. */
export function Busy() {
  return <span className="busy" aria-hidden />;
}

export function StatusBadge({ req }: { req: Req }) {
  return <span className={`status tone-${statusTone(req.status)}`}>{statusLabel(req)}</span>;
}

export function CustomerTag({ children = "customer data" }: { children?: string }) {
  return <span className="tag-customer"><Lock size={12} weight="bold" aria-hidden />{children}</span>;
}

export function TableList({ tables, sensitive }: { tables: string[]; sensitive: string[] }) {
  return (
    <ul className="tables">
      {tables.map((t) => (
        <li key={t}>
          <code>{t}</code>
          {sensitive.includes(t) && <CustomerTag />}
        </li>
      ))}
    </ul>
  );
}

/** The question as the AI received it: each @placeholder drawn as an ink bar naming what was held back. */
export function Redacted({ text }: { text: string }) {
  return (
    <>
      {text.split(/(@(?:id|email|phone)_\d+)/g).map((part, i) => {
        const kind = part.match(/^@(id|email|phone)_\d+$/)?.[1];
        if (!kind) return part;
        return <span key={i} className="bar">{kind === "id" ? "ID" : kind} hidden</span>;
      })}
    </>
  );
}

export function Problem({ title, message, problems = [] }: { title: string; message: string; problems?: string[] }) {
  return (
    <div className="notice notice-stop" role="alert">
      <p><strong>{title}.</strong> {message}</p>
      {problems.length > 0 && <ul>{problems.map((x, i) => <li key={i}>{x}</li>)}</ul>}
    </div>
  );
}
