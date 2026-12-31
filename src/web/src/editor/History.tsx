import { msg } from "../i18n";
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
  get pending() { return msg.history.waitingForItsTurn; },
  get running() { return msg.history.running; },
  get cancelling() { return msg.history.stoppingAfterThisNode; },
  get completed() { return msg.history.finished; },
  get completed_with_errors() { return msg.history.finishedWithErrors; },
  get failed() { return msg.history.failed; },
  get cancelled() { return msg.history.stopped; },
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
      <dialog ref={ref} className="dialog side history-panel" aria-label={msg.history.history} onClose={onClose}>
        <header>
          <h2>{msg.history.history}</h2>
          <button className="icon-button" aria-label={msg.history.close} onClick={() => ref.current?.close()}>
            ×
          </button>
        </header>
        <section>
          <h3>{msg.history.savedVersions}</h3>
          <form
            className="inline-form"
            onSubmit={(e) => {
              e.preventDefault();
              void save();
            }}
          >
            <input
              aria-label={msg.history.nameOfThisVersion}
              placeholder={msg.history.nameThisVersion}
              dir="auto"
              maxLength={255}
              value={label}
              onChange={(e) => setLabel(e.target.value)}
            />
            <button className="button" disabled={saving}>{saving ? msg.history.saving : msg.history.saveVersion}</button>
          </form>
          {(error || snapshots.error) && (
            <p className="error" role="alert">
              {error || errorText(snapshots.error)}
            </p>
          )}
          {snapshots.data?.length === 0 && (
            <p className="hint">{msg.history.saveAVersionBefore}</p>
          )}
          <ul className="history-list">
            {[...(snapshots.data ?? [])]
              .sort((a, b) => Date.parse(b.last_used_at) - Date.parse(a.last_used_at))
              .map((s) => (
                <li key={s.id}>
                  <div>
                    <span dir="auto">
                      {snapshotName(s)}
                      {s.is_current ? msg.history.current : ""}
                    </span>
                    <small>
                      {msg.amount.node(s.node_count)} {msg.history.lastUsed(timeAgo(s.last_used_at))}
                    </small>
                  </div>
                  <div className="snapshot-actions">
                    {subflow && (
                      <button
                        className="button quiet"
                        onClick={() => setCopying({ source: { snapshot_id: s.id }, from: snapshotName(s) })}
                      >
                        <Icon name="copy" />
                        {msg.history.makeACopy}
                      </button>
                    )}
                    <button className="button" disabled={store.running} onClick={() => setRestoring(s)}>
                      <Icon name="undo" />
                      {msg.history.restore}
                    </button>
                    <Menu label={msg.history.moreActionsFor(snapshotName(s))} items={[
                      { label: msg.history.deleteText, icon: "trash", danger: true, disabled: store.running, run: () => setDeleting(s) },
                    ]} />
                  </div>
                </li>
              ))}
          </ul>
        </section>
        {!!subflow && (
          <section>
            <h3>{msg.history.publishedVersions}</h3>
            {published.isLoading && <p className="hint">{msg.history.loadingVersions}</p>}
            {published.error && <p className="error" role="alert">{errorText(published.error)} <button className="button quiet" onClick={() => void published.refetch()}>{msg.history.retry}</button></p>}
            {published.data?.versions.length === 0 && <p className="hint">{msg.history.noPublishedVersionsYet}</p>}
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
                      onClick={() => setCopying({ source: { version: v.number }, from: msg.history.version(v.number) })}
                    >
                      <Icon name="copy" />
                      {msg.history.makeACopy}
                    </button>
                    <button className="button danger" onClick={() => setDropping(v)}>
                      <Icon name="trash" />
                      {msg.history.deleteText}
                    </button>
                  </div>
                </li>
              ))}
            </ul>
          </section>
        )}
        {props.inference && (
          <section>
            <h3>{msg.history.publishedVersions}</h3>
            {flowVersions.isLoading && <p className="hint">{msg.history.loadingVersions}</p>}
            {flowVersions.error && <p className="error" role="alert">{errorText(flowVersions.error)} <button className="button quiet" onClick={() => void flowVersions.refetch()}>{msg.history.retry}</button></p>}
            {flowVersions.data?.length === 0 && <p className="hint">{msg.history.noPublishedVersionsYet}</p>}
            <ul className="history-list">
              {flowVersions.data?.map((v) => (
                <li key={v.number}>
                  <div>
                    <span>{msg.history.version2(v.number)}</span>
                    {v.note && <small dir="auto">{v.note}</small>}
                    <small dir="auto">
                      {msg.history.uses(v.trained.join(", "))} {v.takes_image ? msg.history.takesAnImage : msg.amount.column(v.columns.length)}.
                    </small>
                    <small>{timeAgo(v.created_at)}</small>
                  </div>
                  <div className="snapshot-actions">
                    <button
                      className="button quiet"
                      disabled={store.running}
                      onClick={() => void store.openVersion(v.number).then((opened) => opened && onClose())}
                    >
                      {msg.history.openOnTheCanvas}
                    </button>
                    <button className="button danger" onClick={() => setDroppingFlow(v)}>
                      <Icon name="trash" />
                      {msg.history.deleteText}
                    </button>
                  </div>
                </li>
              ))}
            </ul>
          </section>
        )}
        <section>
          <div className="section-title">
            <h3>{msg.history.recentRuns}</h3>
            {finished.length > 0 && (
              <Menu
                label={msg.history.clearRecentRuns}
                text={msg.history.clear}
                items={[
                  { label: msg.history.clearAllRuns, run: () => setClearing("all") },
                  {
                    label: msg.history.clearRunsWithErrors,
                    run: () => setClearing("with_errors"),
                    disabled: !finished.some(wentWrong),
                  },
                ]}
              />
            )}
          </div>
          {runs.error && <p className="error">{errorText(runs.error)}</p>}
          {(runs.data?.length ?? 0) >= 50 && <p className="hint">{msg.history.theLast50Are}</p>}
          {runs.data?.length === 0 && <p className="hint">{msg.history.thisWorkflowHasNot}</p>}
          <ul className="history-list">
            {runs.data?.map((r) => {
              const words = (
                <>
                  <span className={`run-word ${r.status}`}>{RUN_WORDS[r.status]}</span>
                  <small>
                    {timeAgo(r.created_at)}
                    {r.seconds != null && msg.history.took(timeText(r.seconds))}
                  </small>
                  {r.status === "completed" && r.to_run === 0 && <small>{msg.history.noNewComputation}</small>}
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
          title={clearing === "all" ? msg.history.clearAllRuns2 : msg.history.clearTheRunsWith}
          submit={clearing === "all" ? msg.history.clearAllRuns : msg.history.clearRunsWithErrors}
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
              ? msg.history.everyFinishedRunIs
              : msg.history.runsThatFinishedWith}{" "}{msg.history.savedVersionsAndThe}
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
          title={msg.history.deleteVersion(droppingFlow.number)}
          submit={msg.history.deleteVersion2}
          danger
          onClose={() => setDroppingFlow(null)}
          onSubmit={async () => {
            await api.deleteInferenceVersion(pid, droppingFlow.number);
            void queryClient.invalidateQueries({ queryKey: ["inference"] });
            await queryClient.invalidateQueries({ queryKey: ["inference-versions", pid] });
          }}
        >
          <p>
            {msg.history.itsCopyOfWhat}
          </p>
        </FormDialog>
      )}
      {restoring && (
        <FormDialog
          title={msg.history.restore2(restoring.label || msg.history.version(restoring.version))}
          submit={msg.history.restoreVersion}
          onClose={() => setRestoring(null)}
          onSubmit={async () => {
            await store.restore(restoring, snapshotName(restoring));
            onClose();
          }}
        >
          <p>
            {msg.history.theWorkflowOnThe}
          </p>
        </FormDialog>
      )}
      {deleting && (
        <FormDialog
          title={msg.history.deleteText2(deleting.label || msg.history.version(deleting.version))}
          submit={msg.history.deleteVersion2}
          danger
          onClose={() => setDeleting(null)}
          onSubmit={async () => {
            await api.deleteSnapshot(pid, wid, deleting.id);
            setDeleting(null);
            await refresh();
          }}
        >
          <p>{msg.history.thisSavedVersionWill}</p>
        </FormDialog>
      )}
      {pendingSave && (
        <FormDialog
          title={msg.history.savedVersionLimitReached}
          submit={msg.history.saveAndDeleteVersion}
          danger
          onClose={() => setPendingSave(null)}
          onSubmit={saveWithEviction}
        >
          <p>
            {msg.history.thisWorkflowAlreadyHas}
          </p>
          <p>
            <strong dir="auto">{pendingSave.candidate.label || msg.history.version2(pendingSave.candidate.version)}</strong>
            <br />
            {msg.history.lastUsed2(timeAgo(pendingSave.candidate.last_used_at))}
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
