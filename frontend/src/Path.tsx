// Where a request stands between the question and the data. Every step states a recorded fact.
import { useState } from "react";
import { CaretDown, Check, X } from "@phosphor-icons/react";
import type { Req } from "./api";
import { clock, seconds } from "./format";
import { StepDetail } from "./StepDetail";
import { Busy } from "./ui";

type State = "done" | "you" | "busy" | "stop" | "todo";
export interface Step { state: State; label: string; detail?: string }

const SPOKEN: Record<State, string> = {
  done: "done", you: "needs you", busy: "in progress", stop: "stopped", todo: "not yet",
};

export function modelName(model: string | null): string {
  return model?.split("/").pop()?.replace(":free", "") ?? "";
}

export const WRITING_STEPS: Step[] = [
  { state: "done", label: "Asked", detail: "just now" },
  { state: "busy", label: "Writing SQL", detail: "from table descriptions" },
  { state: "todo", label: "Checks" },
  { state: "todo", label: "Your approval" },
  { state: "todo", label: "Read only run" },
];

export function stepsFor(r: Req): Step[] {
  const asked: Step = { state: "done", label: "Asked", detail: clock(r.created_at) };
  const todo = (label: string): Step => ({ state: "todo", label });
  if (r.status === "needs_clarification") {
    return [asked, { state: "you", label: "Your answer", detail: "the AI needs a detail" },
      todo("Checks"), todo("Your approval"), todo("Read only run")];
  }
  if (r.status === "answered") {
    return [asked, { state: "done", label: "You answered", detail: clock(r.reviewed_at) },
      { state: "todo", label: "Continues in a new request" }];
  }
  if (r.status === "generation_failed") {
    return [asked, { state: "stop", label: "No SQL written" }, todo("Checks"), todo("Your approval"), todo("Read only run")];
  }
  const written: Step = r.reused_from
    ? { state: "done", label: "SQL reused", detail: "no AI call" }
    : { state: "done", label: "SQL written", detail: [modelName(r.model), r.latency_ms != null && seconds(r.latency_ms)].filter(Boolean).join(", ") };
  const checked: Step = { state: "done", label: "Checks passed", detail: "no data read" };
  const approved: Step = {
    state: "done", label: r.edited ? "Approved, edited" : "Approved",
    detail: [r.reviewer, clock(r.reviewed_at)].filter(Boolean).join(", "),
  };
  switch (r.status) {
    case "pending_review":
      return [asked, written, checked, { state: "you", label: "Your approval", detail: "nothing has run" }, todo("Read only run")];
    case "rejected":
      return [asked, written, checked, { state: "stop", label: "Rejected", detail: clock(r.reviewed_at) }, { state: "todo", label: "Never ran" }];
    case "executing":
      return [asked, written, checked, approved, { state: "busy", label: "Running", detail: "read only" }];
    case "failed":
      return [asked, written, checked, approved, { state: "stop", label: "Run failed" }];
    default:
      return [asked, written, checked, approved, { state: "done", label: "Ran read only", detail: seconds(r.duration_ms) }];
  }
}

/** With req, each finished step opens to show what happened in it. */
export function Path({ steps, req }: { steps: Step[]; req?: Req }) {
  const [open, setOpen] = useState<number | null>(null);
  const current = steps.findIndex((s) => s.state !== "done");
  const at = current === -1 ? steps.length - 1 : current;
  const shown = open ?? at;
  return (
    <div className="path-wrap">
    <ol className="path" aria-label="Progress of this request">
      {steps.map((s, i) => {
        const inside = <>
          <span className="step-dot" aria-hidden>
            {s.state === "done" && <Check size={12} weight="bold" />}
            {s.state === "stop" && <X size={12} weight="bold" />}
            {s.state === "busy" && <Busy />}
          </span>
          <span className="step-text">
            <span className="step-label">{s.label}{req && s.state !== "todo" && <CaretDown className="step-caret" size={12} weight="bold" aria-hidden />}<span className="sr-only"> ({SPOKEN[s.state]})</span></span>
            {s.detail && <span className="step-detail">{s.detail}</span>}
          </span>
        </>;
        return (
          <li key={i} className={`step step-${s.state}${i === shown ? " is-current" : ""}${i === open ? " is-open" : ""}`} aria-current={i === at ? "step" : undefined}>
            {req && s.state !== "todo"
              ? <button className="step-in" aria-expanded={i === open} aria-controls={i === open ? "step-panel" : undefined} onClick={() => setOpen(i === open ? null : i)}>{inside}</button>
              : <span className="step-in">{inside}</span>}
          </li>
        );
      })}
    </ol>
    {req && open !== null && steps[open].state !== "todo" && <StepDetail key={open} step={open} req={req} onClose={() => setOpen(null)} />}
    </div>
  );
}
