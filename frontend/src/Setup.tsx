// Shown while BigQuery access isn't confirmed: what to do first, the raw error only on request.
import { Plugs } from "@phosphor-icons/react";

export function Setup({ problems }: { problems: string[] }) {
  const placeholder = problems.some((p) => p.includes("your-gcp-project-id"));
  const noJobs = problems.some((p) => p.includes("bigquery.jobs.create"));
  return (
    <section className="setup" aria-labelledby="setup-title">
      <Plugs size={24} aria-hidden />
      <div>
        <h2 id="setup-title">BigQuery isn't connected, so queries are blocked</h2>
        {placeholder ? (
          <p>
            <code>GCP_PROJECT</code> in <code>.env</code> still has the placeholder name. Put your Google Cloud project ID there,
            then restart <code>python -m app</code>.
          </p>
        ) : noJobs ? (
          <p>
            The Google account in use can't run queries in this project. Ask the project owner to give it the BigQuery Job User role,
            then restart <code>python -m app</code>.
          </p>
        ) : (
          <p>VoxQuery only runs when its access is confirmed as read only. Open the error details, fix the problem, then restart <code>python -m app</code>.</p>
        )}
        {problems.length > 0 && (
          <details>
            <summary>Error details</summary>
            <ul>{problems.map((x, i) => <li key={i}>{x}</li>)}</ul>
          </details>
        )}
      </div>
    </section>
  );
}
