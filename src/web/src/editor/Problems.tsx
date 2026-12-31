import { msg } from "../i18n";
import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { type ApiNode, type Run, type RunPlace } from "../api";
import { useApi } from "../where";
import { type Problem, runProblems } from "../graph";
import { errorText } from "../ui";

/** The first line of an error, short enough for a list. */
const firstLine = (error: string) => error.split("\n")[0]!.replace(/^Error:\s*/, "");

function Skipped({ failed, skipped }: { failed: Problem[]; skipped: Problem[] }) {
  const because = failed.length === 1 ? msg.problems.it : msg.problems.them;
  return <p className="hint">{msg.problems.notRunBecauseOf(because, skipped.map((p) => p.name).join(", "))}</p>;
}

/** Shown at the end of a run that went wrong, until it is closed. */
export function ProblemsPopup(props: {
  run: Run;
  nodes: ApiNode[];
  onShow: (id: string) => void;
  onClose: () => void;
}) {
  const { failed, skipped } = runProblems(props.run, props.nodes);
  // The button goes through the failed nodes in the order they ran, then starts again.
  const shown = failed.filter((p) => p.present);
  const [next, setNext] = useState(0);
  const [collapsed, setCollapsed] = useState(false);
  function show(id: string, index: number) {
    props.onShow(id);
    setNext(index + 1);
    setCollapsed(true);
  }
  const target = shown[next % Math.max(shown.length, 1)];
  return (
    <section className="problems-popup" role="alert" aria-label={msg.problems.problemsInTheLast}>
      <h3>
        <button className="link" aria-expanded={!collapsed} onClick={() => setCollapsed(!collapsed)}>
          {collapsed ? msg.problems.showProblems : msg.problems.hideDetails}
        </button>{" "}
        {failed.length === 1 ? msg.problems.failed(failed[0]!.name) : msg.problems.nodesFailed(failed.length)}
        {skipped.length > 0 && <span> {msg.problems.skipped(skipped.length)}</span>}
      </h3>
      {!collapsed && failed.map((p) => (
        <p key={p.id} className="problem-line" dir="auto">
          {failed.length > 1 &&
            (p.present ? (
              <button
                className="link"
                title={msg.problems.showItOnThe}
                onClick={() => show(p.id, shown.indexOf(p))}
              >
                {p.name}:
              </button>
            ) : (
              <strong>{p.name}: </strong>
            ))}{" "}
          {firstLine(p.error)}
        </p>
      ))}
      {!collapsed && skipped.length > 0 && <Skipped failed={failed} skipped={skipped} />}
      <div className="actions">
        <button className="button quiet" onClick={props.onClose}>
          {msg.problems.ok}
        </button>
        {!collapsed && target && (
          <button
            className="button primary"
            onClick={() => show(target.id, next)}
          >
            {msg.problems.show} {failed.length > 1 ? target.name : msg.problems.it}
          </button>
        )}
      </div>
    </section>
  );
}

/** What went wrong in one of the recent runs, read when it is opened. */
export function RunProblems(props: { runId: string; place: RunPlace; nodes: ApiNode[]; onShow: (id: string) => void }) {
  const api = useApi();
  const run = useQuery({ queryKey: ["run", props.runId], queryFn: () => api.runDetails(props.runId, props.place) });
  if (run.error) return <p className="error">{errorText(run.error)}</p>;
  if (!run.data) return <p className="hint">{msg.problems.opening}</p>;
  const { failed, skipped } = runProblems(run.data, props.nodes);
  if (!failed.length) return <p className="hint">{msg.problems.noNodeFailedIn}</p>;
  return (
    <div className="run-problems">
      <ul>
        {failed.map((p) => (
          <li key={p.id}>
            {p.present ? (
              <button className="link" onClick={() => props.onShow(p.id)} title={msg.problems.showItOnThe}>
                {p.name}
              </button>
            ) : (
              <strong>{p.name}</strong>
            )}
            <p dir="auto">{firstLine(p.error)}</p>
          </li>
        ))}
      </ul>
      {skipped.length > 0 && <Skipped failed={failed} skipped={skipped} />}
    </div>
  );
}
