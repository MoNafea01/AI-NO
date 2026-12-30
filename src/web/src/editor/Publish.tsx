import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { type SubflowPort } from "../api";
import { useApi } from "../where";
import { errorText, FormDialog, timeAgo, useToast } from "../ui";
import type { WorkflowStore } from "./useWorkflow";

/** Keeps the subflow as it is now under the next number. */
export function Publish({ id, store }: { id: string; store: WorkflowStore }) {
  const [open, setOpen] = useState(false);
  return (
    <>
      <button
        className="button"
        disabled={store.running || store.starting || store.saveState === "failed"}
        aria-disabled={store.invalid || undefined}
        onClick={async () => {
          if (await store.ready()) setOpen(true);
        }}
      >
        Publish
      </button>
      {open && <PublishDialog id={id} store={store} onClose={() => setOpen(false)} />}
    </>
  );
}

const names = (ports: SubflowPort[]) => ports.map((p) => p.name).join(", ") || "none";

function PublishDialog({ id, store, onClose }: { id: string; store: WorkflowStore; onClose: () => void }) {
  const api = useApi();
  const queryClient = useQueryClient();
  const toast = useToast();
  // Asked again each time it opens: the answer is about what is drawn now.
  const subflow = useQuery({
    queryKey: ["subflow", id],
    queryFn: () => api.subflow(id),
    gcTime: 0,
    refetchOnWindowFocus: false,
  });
  const { data } = subflow;
  const problems = data?.changed ? data.problems : [];
  const ready = !!data?.changed && !problems.length;
  const untested = ready ? data.untested : [];

  return (
    <FormDialog
      title={data ? (data.changed ? `Publish version ${data.next_version}` : `Version ${data.version?.number} is up to date`) : "Publish"}
      submit={untested.length ? "Publish anyway" : "Publish"}
      blocked={!ready || store.running || store.invalid || store.saveState !== "saved"}
      onClose={onClose}
      onSubmit={async ({ note = "" }) => {
        if (!ready || store.running || !(await store.ready())) throw new Error("Check your changes before publishing.");
        const made = await api.publishSubflow(id, note, untested.length > 0);
        void queryClient.invalidateQueries({ queryKey: ["subflows"] });
        await queryClient.invalidateQueries({ queryKey: ["subflow-uses", id] });
        const behind = (await api.subflowUses(id).catch(() => [])).filter((u) => u.version < made.number).length;
        toast(
          behind
            ? `Published version ${made.number}. ${behind === 1 ? "One place still uses" : `${behind} places still use`} an older one: see "Used in"`
            : `Published version ${made.number}`,
        );
      }}
    >
      {subflow.error && (
        <p className="error" role="alert">
          {errorText(subflow.error)}
        </p>
      )}
      {!data && !subflow.error && <p className="hint">Checking the subflow…</p>}
      {data && !data.changed && <p>Nothing has changed since it was published.</p>}
      {problems.length > 0 && (
        <div role="alert">
          <p>Put this right first:</p>
          <ul className="publish-list">
            {problems.map((p) => (
              <li key={p} dir="auto">
                {p}
              </li>
            ))}
          </ul>
        </div>
      )}
      {untested.length > 0 && (
        <p className="todo-text" dir="auto">
          Not run successfully since the last change: {untested.join(", ")}.
        </p>
      )}
      {ready && (
        <>
          <p>A version never changes. You can go on editing the subflow and publish the next one when it's ready.</p>
          {data.left_out.length > 0 && (
            <p className="hint" dir="auto">
              Not included, as it doesn't lead to a Subflow Output: {data.left_out.join(", ")}.
            </p>
          )}
          <label className="field">
            What changed <small>Optional</small>
            <textarea name="note" dir="auto" rows={2} maxLength={2000} autoFocus />
          </label>
        </>
      )}
      {!!data?.versions.length && (
        <details className="versions">
          <summary>Published versions ({data.versions.length})</summary>
          <ol>
            {data.versions.map((v) => (
              <li key={v.number}>
                <strong>Version {v.number}</strong> <small>{timeAgo(v.created_at)}</small>
                {v.note && <p dir="auto">{v.note}</p>}
                <small dir="auto">
                  Inputs: {names(v.inputs)}. Outputs: {names(v.outputs)}.
                </small>
              </li>
            ))}
          </ol>
        </details>
      )}
    </FormDialog>
  );
}
