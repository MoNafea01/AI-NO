import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { type ApiNode, type Run, type RunPlace } from "../api";
import { useApi } from "../where";
import { type Problem, runProblems } from "../graph";
import { errorText } from "../ui";

/** The first line of an error, short enough for a list. */
const firstLine = (error: string) => error.split("\n")[0]!.replace(/^Error:\s*/, "");

function Skipped({ failed, skipped }: { failed: Problem[]; skipped: Problem[] }) {
  const because = failed.length === 1 ? "it" : "them";
  return <p className="hint">Not run, because of {because}: {skipped.map((p) => p.name).join(", ")}</p>;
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
  const target = shown[next % Math.max(shown.length, 1)];
  return (
    <section className="problems-popup" role="alert" aria-label="Problems in the last run">
      <h3>
        {failed.length === 1 ? `${failed[0]!.name} failed` : `${failed.length} nodes failed`}
        {skipped.length > 0 && <span> · {skipped.length} skipped</span>}
      </h3>
      {failed.slice(0, 3).map((p) => (
        <p key={p.id} className="problem-line" dir="auto">
          {failed.length > 1 &&
            (p.present ? (
              <button
                className="link"
                title="Show it on the canvas"
                onClick={() => {
                  props.onShow(p.id);
                  setNext((shown.indexOf(p) + 1) % shown.length);
                }}
              >
                {p.name}:
              </button>
            ) : (
              <strong>{p.name}: </strong>
            ))}{" "}
          {firstLine(p.error)}
        </p>
      ))}
      {skipped.length > 0 && <Skipped failed={failed} skipped={skipped} />}
      <div className="actions">
        <button className="button quiet" onClick={props.onClose}>
          OK
        </button>
        {target && (
          <button
            className="button primary"
            onClick={() => {
              props.onShow(target.id);
              setNext((i) => (i + 1) % shown.length);
            }}
          >
            Show {failed.length > 1 ? target.name : "it"}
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
  if (!run.data) return <p className="hint">Opening…</p>;
  const { failed, skipped } = runProblems(run.data, props.nodes);
  if (!failed.length) return <p className="hint">No node failed in this run.</p>;
  return (
    <div className="run-problems">
      <ul>
        {failed.map((p) => (
          <li key={p.id}>
            {p.present ? (
              <button className="link" onClick={() => props.onShow(p.id)} title="Show it on the canvas">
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
