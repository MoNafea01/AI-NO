import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { api, type FlowPort } from "../api";
import { errorText, FormDialog, timeAgo, useToast } from "../ui";
import type { WorkflowStore } from "./useWorkflow";

/** Keeps the flow as it is now under the next number. */
export function Publish({ id, store }: { id: string; store: WorkflowStore }) {
  const [open, setOpen] = useState(false);
  return (
    <>
      <button className="button" disabled={store.running} onClick={() => setOpen(true)}>
        Publish
      </button>
      {open && <PublishDialog id={id} store={store} onClose={() => setOpen(false)} />}
    </>
  );
}

const names = (ports: FlowPort[]) => ports.map((p) => p.name).join(", ") || "none";

function PublishDialog({ id, store, onClose }: { id: string; store: WorkflowStore; onClose: () => void }) {
  const queryClient = useQueryClient();
  const toast = useToast();
  // Asked again each time it opens: the answer is about what is drawn now.
  const flow = useQuery({
    queryKey: ["flow", id],
    queryFn: async () => {
      await store.settled();
      return api.flow(id);
    },
    gcTime: 0,
    refetchOnWindowFocus: false,
  });
  const { data } = flow;
  const next = (data?.version?.number ?? 0) + 1;
  const problems = data?.changed ? data.problems : [];
  const ready = !!data?.changed && !problems.length;
  const untested = ready ? data.untested : [];

  return (
    <FormDialog
      title={data ? (data.changed ? `Publish version ${next}` : `Version ${next - 1} is up to date`) : "Publish"}
      submit={untested.length ? "Publish anyway" : "Publish"}
      blocked={!ready}
      onClose={onClose}
      onSubmit={async ({ note = "" }) => {
        const made = await api.publishFlow(id, note, untested.length > 0);
        void queryClient.invalidateQueries({ queryKey: ["flows"] });
        await queryClient.invalidateQueries({ queryKey: ["flow-uses", id] });
        const behind = (await api.flowUses(id).catch(() => [])).filter((u) => u.version < made.number).length;
        toast(
          behind
            ? `Published version ${made.number}. ${behind === 1 ? "One place still uses" : `${behind} places still use`} an older one: see "Used in"`
            : `Published version ${made.number}`,
        );
      }}
    >
      {flow.error && (
        <p className="error" role="alert">
          {errorText(flow.error)}
        </p>
      )}
      {!data && !flow.error && <p className="hint">Checking the flow…</p>}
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
          <p>A version never changes. You can go on editing the flow and publish the next one when it's ready.</p>
          {data.left_out.length > 0 && (
            <p className="hint" dir="auto">
              Not included, as it doesn't lead to a Flow Output: {data.left_out.join(", ")}.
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
