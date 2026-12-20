import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { api, type RunStatus, type Snapshot } from "../api";
import { errorText, FormDialog, timeAgo } from "../ui";
import type { WorkflowStore } from "./useWorkflow";

export const RUN_WORDS: Record<RunStatus, string> = {
  pending: "Waiting for its turn",
  running: "Running",
  cancelling: "Stopping after this node",
  completed: "Finished",
  completed_with_errors: "Finished with errors",
  failed: "Failed",
  cancelled: "Stopped",
};

/** Saved versions of the workflow, and its recent runs. */
export function History({ store, onClose }: { store: WorkflowStore; onClose: () => void }) {
  const { pid, wid } = store;
  const ref = useRef<HTMLDialogElement>(null);
  const queryClient = useQueryClient();
  const [error, setError] = useState("");
  const [restoring, setRestoring] = useState<Snapshot | null>(null);
  const [label, setLabel] = useState("");
  const snapshots = useQuery({ queryKey: ["snapshots", wid], queryFn: () => api.snapshots(pid, wid) });
  const runs = useQuery({ queryKey: ["runs", wid], queryFn: () => api.runs(pid, wid) });
  const refresh = () => queryClient.invalidateQueries({ queryKey: ["snapshots", wid] });
  useEffect(() => ref.current?.showModal(), []);

  async function save() {
    setError("");
    try {
      await store.settled();
      await api.saveSnapshot(pid, wid, label.trim());
      setLabel("");
      await refresh();
    } catch (e) {
      setError(errorText(e));
    }
  }

  return (
    <>
      <dialog ref={ref} className="dialog side" aria-label="History" onClose={onClose}>
        <header>
          <h2>History</h2>
          <button className="icon-button" aria-label="Close" onClick={() => ref.current?.close()}>
            ×
          </button>
        </header>
        <section>
          <h3>Saved versions</h3>
          <form
            className="inline-form"
            onSubmit={(e) => {
              e.preventDefault();
              void save();
            }}
          >
            <input
              aria-label="Name of this version"
              placeholder="Name this version"
              dir="auto"
              maxLength={255}
              value={label}
              onChange={(e) => setLabel(e.target.value)}
            />
            <button className="button">Save version</button>
          </form>
          {(error || snapshots.error) && (
            <p className="error" role="alert">
              {error || errorText(snapshots.error)}
            </p>
          )}
          {snapshots.data?.length === 0 && (
            <p className="hint">Save a version before a big change, and you can always come back to it.</p>
          )}
          <ul className="history-list">
            {[...(snapshots.data ?? [])]
              .sort((a, b) => b.version - a.version)
              .map((s) => (
                <li key={s.id}>
                  <div>
                    <span dir="auto">{s.label || `Version ${s.version}`}</span>
                    <small>
                      {s.node_count} {s.node_count === 1 ? "node" : "nodes"}, {timeAgo(s.created_at)}
                    </small>
                  </div>
                  <button className="button quiet" disabled={store.running} onClick={() => setRestoring(s)}>
                    Restore
                  </button>
                </li>
              ))}
          </ul>
        </section>
        <section>
          <h3>Recent runs</h3>
          {runs.error && <p className="error">{errorText(runs.error)}</p>}
          {runs.data?.length === 0 && <p className="hint">This workflow has not run yet.</p>}
          <ul className="history-list">
            {runs.data?.map((r) => (
              <li key={r.id}>
                <div>
                  <span className={`run-word ${r.status}`}>{RUN_WORDS[r.status]}</span>
                  <small>{timeAgo(r.created_at)}</small>
                  {r.error && <small>{r.error}</small>}
                </div>
              </li>
            ))}
          </ul>
        </section>
      </dialog>
      {/* Beside the panel, not inside it: a dialog's "close" event reaches its React parents. */}
      {restoring && (
        <FormDialog
          title={`Restore ${restoring.label || `version ${restoring.version}`}?`}
          submit="Restore version"
          onClose={() => setRestoring(null)}
          onSubmit={async () => {
            await store.settled();
            await api.restoreSnapshot(pid, wid, restoring.id);
            await store.reload();
            onClose();
          }}
        >
          <p>
            The workflow on the canvas is replaced, and its results are removed until you run it again.
            Save a version first if you want to keep it.
          </p>
        </FormDialog>
      )}
    </>
  );
}
