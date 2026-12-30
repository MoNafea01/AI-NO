import { Icon } from "../icons";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { ApiError, type InferenceVersion, type SubflowSource, type SubflowVersion, isActive, type RunStatus, type Snapshot } from "../api";
import { useApi } from "../where";
import { formatValue, timeText } from "../graph";
import { errorText, FormDialog, Menu, timeAgo } from "../ui";
import { CopySubflow, snapshotName, versionName } from "./CopySubflow";
import { DeleteVersion } from "./DeleteVersion";
import { RunProblems } from "./Problems";
import type { WorkflowStore } from "./useWorkflow";
import "./history-layout.css";

export const RUN_WORDS: Record<RunStatus, string> = {
  pending: "Waiting for its turn",
  running: "Running",
  cancelling: "Stopping after this node",
  completed: "Finished",
  completed_with_errors: "Finished with errors",
  failed: "Failed",
  cancelled: "Stopped",
};

const wentWrong = (r: { status: RunStatus }) => r.status === "completed_with_errors" || r.status === "failed";

/** Saved versions of the workflow, and its recent runs. */
export function History(props: {
  store: WorkflowStore;
  /** What is open, if it is a subflow: its versions can become subflows of their own. */
  subflow: { id: string; name: string; description: string | null } | undefined;
  /** Whether an inference flow is open, which has versions too. */
  inference: boolean;
  onClose: () => void;
  onShowNode: (id: string) => void;
}) {
  const api = useApi();
  const { store, subflow, onClose } = props;
  const { pid, wid, place } = store;
  const [opened, setOpened] = useState<string | null>(null);
  const [clearing, setClearing] = useState<"all" | "with_errors" | null>(null);
  const ref = useRef<HTMLDialogElement>(null);
  const queryClient = useQueryClient();
  const [error, setError] = useState("");
  const [restoring, setRestoring] = useState<Snapshot | null>(null);
  const [deleting, setDeleting] = useState<Snapshot | null>(null);
  const [copying, setCopying] = useState<{ source: SubflowSource; from: string } | null>(null);
  const [dropping, setDropping] = useState<SubflowVersion | null>(null);
  const published = useQuery({ queryKey: ["subflow", pid], queryFn: () => api.subflow(pid), enabled: !!subflow, staleTime: 0 });
  const [droppingFlow, setDroppingFlow] = useState<InferenceVersion | null>(null);
  const flowVersions = useQuery({
    queryKey: ["inference-versions", pid],
    queryFn: () => api.inferenceVersions(pid),
    enabled: props.inference,
  });
  const [pendingSave, setPendingSave] = useState<{
    label: string;
    candidate: Pick<Snapshot, "id" | "version" | "label" | "last_used_at">;
  } | null>(null);
  const [label, setLabel] = useState("");
  const [saving, setSaving] = useState(false);
  const saveLock = useRef(false);
  const snapshots = useQuery({ queryKey: ["snapshots", wid], queryFn: () => api.snapshots(pid, wid) });
  const runs = useQuery({ queryKey: ["runs", wid, place], queryFn: () => api.runs(pid, wid, place) });
  const finished = (runs.data ?? []).filter((r) => !isActive(r.status));
  const refresh = () => queryClient.invalidateQueries({ queryKey: ["snapshots", wid] });
  useEffect(() => ref.current?.showModal(), []);

  async function save() {
    if (saveLock.current) return;
    saveLock.current = true;
    setSaving(true);
    setError("");
    try {
      await store.settled();
      const existing = await api.snapshots(pid, wid);
      if (existing.length >= 10) {
        const candidate = existing[existing.length - 1]!;
        setPendingSave({
          label: label.trim(),
          candidate: {
            id: candidate.id,
            version: candidate.version,
            label: candidate.label,
            last_used_at: candidate.last_used_at,
          },
        });
        return;
      }
      await api.saveSnapshot(pid, wid, label.trim());
      setLabel("");
      await refresh();
    } catch (e) {
      const candidate = evictionCandidate(e);
      if (candidate) setPendingSave({ label: label.trim(), candidate });
      else setError(errorText(e));
    } finally {
      saveLock.current = false;
      setSaving(false);
    }
  }

  async function saveWithEviction() {
    if (!pendingSave) return;
    await store.settled();
    try {
      await api.saveSnapshot(pid, wid, pendingSave.label, pendingSave.candidate.id);
    } catch (e) {
      const candidate = evictionCandidate(e);
      if (candidate) setPendingSave({ ...pendingSave, candidate });
      throw e;
    }
    setPendingSave(null);
    setLabel("");
    await refresh();
  }

  return (
    <>
      <dialog ref={ref} className="dialog side history-panel" aria-label="History" onClose={onClose}>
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
            <button className="button" disabled={saving}>{saving ? "Saving…" : "Save version"}</button>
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
              .sort((a, b) => Date.parse(b.last_used_at) - Date.parse(a.last_used_at))
              .map((s) => (
                <li key={s.id}>
                  <div>
                    <span dir="auto">
                      {snapshotName(s)}
                      {s.is_current ? " · Current" : ""}
                    </span>
                    <small>
                      {s.node_count} {s.node_count === 1 ? "node" : "nodes"} · last used {timeAgo(s.last_used_at)}
                    </small>
                  </div>
                  <div className="snapshot-actions">
                    {subflow && (
                      <button
                        className="button quiet"
                        onClick={() => setCopying({ source: { snapshot_id: s.id }, from: snapshotName(s) })}
                      >
                        <Icon name="copy" />
                        Make a copy
                      </button>
                    )}
                    <button className="button" disabled={store.running} onClick={() => setRestoring(s)}>
                      <Icon name="undo" />
                      Restore
                    </button>
                    <Menu label={`More actions for ${snapshotName(s)}`} items={[
                      { label: "Delete", icon: "trash", danger: true, disabled: store.running, run: () => setDeleting(s) },
                    ]} />
                  </div>
                </li>
              ))}
          </ul>
        </section>
        {!!subflow && (
          <section>
            <h3>Published versions</h3>
            {published.isLoading && <p className="hint">Loading versions…</p>}
            {published.error && <p className="error" role="alert">{errorText(published.error)} <button className="button quiet" onClick={() => void published.refetch()}>Retry</button></p>}
            {published.data?.versions.length === 0 && <p className="hint">No published versions yet.</p>}
            <ul className="history-list">
              {published.data?.versions.map((v) => (
                <li key={v.number}>
                  <div>
                    <span>{versionName(v)}</span>
                    {v.note && <small dir="auto">{v.note}</small>}
                    <small>{timeAgo(v.created_at)}</small>
                  </div>
                  <div className="snapshot-actions">
                    <button
                      className="button quiet"
                      onClick={() => setCopying({ source: { version: v.number }, from: `version ${v.number}` })}
                    >
                      <Icon name="copy" />
                      Make a copy
                    </button>
                    <button className="button danger" onClick={() => setDropping(v)}>
                      <Icon name="trash" />
                      Delete
                    </button>
                  </div>
                </li>
              ))}
            </ul>
          </section>
        )}
        {props.inference && (
          <section>
            <h3>Published versions</h3>
            {flowVersions.isLoading && <p className="hint">Loading versions…</p>}
            {flowVersions.error && <p className="error" role="alert">{errorText(flowVersions.error)} <button className="button quiet" onClick={() => void flowVersions.refetch()}>Retry</button></p>}
            {flowVersions.data?.length === 0 && <p className="hint">No published versions yet.</p>}
            <ul className="history-list">
              {flowVersions.data?.map((v) => (
                <li key={v.number}>
                  <div>
                    <span>Version {v.number}</span>
                    {v.note && <small dir="auto">{v.note}</small>}
                    <small dir="auto">
                      Uses {v.trained.join(", ")}. {v.takes_image ? "Takes an image" : v.columns.length === 1 ? "1 column" : `${v.columns.length} columns`}.
                    </small>
                    <small>{timeAgo(v.created_at)}</small>
                  </div>
                  <div className="snapshot-actions">
                    <button
                      className="button quiet"
                      disabled={store.running}
                      onClick={() => void store.openVersion(v.number).then((opened) => opened && onClose())}
                    >
                      Open on the canvas
                    </button>
                    <button className="button danger" onClick={() => setDroppingFlow(v)}>
                      <Icon name="trash" />
                      Delete
                    </button>
                  </div>
                </li>
              ))}
            </ul>
          </section>
        )}
        <section>
          <div className="section-title">
            <h3>Recent runs</h3>
            {finished.length > 0 && (
              <Menu
                label="Clear recent runs"
                text="Clear"
                items={[
                  { label: "Clear all runs", run: () => setClearing("all") },
                  {
                    label: "Clear runs with errors",
                    run: () => setClearing("with_errors"),
                    disabled: !finished.some(wentWrong),
                  },
                ]}
              />
            )}
          </div>
          {runs.error && <p className="error">{errorText(runs.error)}</p>}
          {(runs.data?.length ?? 0) >= 50 && <p className="hint">The last 50 are kept. Older ones are deleted.</p>}
          {runs.data?.length === 0 && <p className="hint">This workflow has not run yet.</p>}
          <ul className="history-list">
            {runs.data?.map((r) => {
              const words = (
                <>
                  <span className={`run-word ${r.status}`}>{RUN_WORDS[r.status]}</span>
                  <small>
                    {timeAgo(r.created_at)}
                    {r.seconds != null && `, took ${timeText(r.seconds)}`}
                  </small>
                  {r.status === "completed" && r.to_run === 0 && <small>No new computation</small>}
                  {r.scores?.map((score, i) => (
                    <small key={i} dir="auto">{score.node}: {score.name.replaceAll("_", " ")} {formatValue(score.value)}</small>
                  ))}
                  {r.error && <small>{r.error}</small>}
                </>
              );
              if (!wentWrong(r)) {
                return (
                  <li key={r.id}>
                    <div>{words}</div>
                  </li>
                );
              }
              // A run that went wrong opens to the nodes that failed.
              return (
                <li key={r.id}>
                  <details
                    className="run-details"
                    open={opened === r.id}
                    onToggle={(e) => {
                      const open = e.currentTarget.open;
                      setOpened((was) => (open ? r.id : was === r.id ? null : was));
                    }}
                  >
                    <summary>{words}</summary>
                    {opened === r.id && (
                      <RunProblems
                        runId={r.id}
                        place={place}
                        nodes={store.nodes ?? []}
                        onShow={(id) => {
                          onClose();
                          props.onShowNode(id);
                        }}
                      />
                    )}
                  </details>
                </li>
              );
            })}
          </ul>
        </section>
      </dialog>
      {/* Beside the panel, not inside it: a dialog's "close" event reaches its React parents. */}
      {clearing && (
        <FormDialog
          title={clearing === "all" ? "Clear all runs?" : "Clear the runs with errors?"}
          submit={clearing === "all" ? "Clear all runs" : "Clear runs with errors"}
          danger
          onClose={() => setClearing(null)}
          onSubmit={async () => {
            await api.clearRuns(pid, wid, clearing, place);
            setOpened(null);
            await queryClient.invalidateQueries({ queryKey: ["runs", wid] });
          }}
        >
          <p>
            {clearing === "all"
              ? "Every finished run is removed from this list, with what it recorded."
              : "Runs that finished with errors or failed are removed from this list. The others stay."}{" "}
            Saved versions, and the results now on the canvas, are kept. This can't be undone.
          </p>
        </FormDialog>
      )}
      {copying && subflow && <CopySubflow subflow={subflow} {...copying} onClose={() => setCopying(null)} />}
      {dropping && (
        <DeleteVersion
          id={pid}
          version={dropping}
          only={published.data?.versions.length === 1}
          onClose={() => setDropping(null)}
        />
      )}
      {droppingFlow && (
        <FormDialog
          title={`Delete version ${droppingFlow.number}?`}
          submit="Delete version"
          danger
          onClose={() => setDroppingFlow(null)}
          onSubmit={async () => {
            await api.deleteInferenceVersion(pid, droppingFlow.number);
            void queryClient.invalidateQueries({ queryKey: ["inference"] });
            await queryClient.invalidateQueries({ queryKey: ["inference-versions", pid] });
          }}
        >
          <p>
            Its copy of what was trained is deleted too. The canvas and the other versions stay as they are. This can't be
            undone.
          </p>
        </FormDialog>
      )}
      {restoring && (
        <FormDialog
          title={`Restore ${restoring.label || `version ${restoring.version}`}?`}
          submit="Restore version"
          onClose={() => setRestoring(null)}
          onSubmit={async () => {
            await store.restore(restoring, snapshotName(restoring));
            onClose();
          }}
        >
          <p>
            The workflow on the canvas is replaced, and its results are removed until you run it again.
            Other saved versions stay available. Undo brings back what is there now, without its results.
          </p>
        </FormDialog>
      )}
      {deleting && (
        <FormDialog
          title={`Delete ${deleting.label || `version ${deleting.version}`}?`}
          submit="Delete version"
          danger
          onClose={() => setDeleting(null)}
          onSubmit={async () => {
            await api.deleteSnapshot(pid, wid, deleting.id);
            setDeleting(null);
            await refresh();
          }}
        >
          <p>This saved version will be permanently removed. Other saved versions will stay available.</p>
        </FormDialog>
      )}
      {pendingSave && (
        <FormDialog
          title="Saved version limit reached"
          submit="Save and delete version"
          danger
          onClose={() => setPendingSave(null)}
          onSubmit={saveWithEviction}
        >
          <p>
            This workflow already has 10 saved versions. Saving will remove the least recently used version:
          </p>
          <p>
            <strong dir="auto">{pendingSave.candidate.label || `Version ${pendingSave.candidate.version}`}</strong>
            <br />
            Last used {timeAgo(pendingSave.candidate.last_used_at)}
          </p>
        </FormDialog>
      )}
    </>
  );
}

function evictionCandidate(error: unknown): Pick<Snapshot, "id" | "version" | "label" | "last_used_at"> | null {
  if (!(error instanceof ApiError) || error.status !== 409 || !error.detail || typeof error.detail !== "object") {
    return null;
  }
  const candidate = (error.detail as { candidate?: unknown }).candidate;
  if (!candidate || typeof candidate !== "object") return null;
  const value = candidate as Record<string, unknown>;
  if (
    typeof value.id !== "string" ||
    typeof value.version !== "number" ||
    typeof value.last_used_at !== "string" ||
    (value.label !== null && typeof value.label !== "string")
  ) {
    return null;
  }
  return {
    id: value.id,
    version: value.version,
    label: value.label,
    last_used_at: value.last_used_at,
  };
}
