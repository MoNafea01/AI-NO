import { msg } from "../i18n";
import { Icon } from "../icons";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { type ApiNode, type SubflowPort } from "../api";
import { nodeTitle } from "../graph";
import { useApi } from "../where";
import { errorText, FormDialog, timeAgo, useToast } from "../ui";
import type { WorkflowStore } from "./useWorkflow";

type PublishProps = { id: string; store: WorkflowStore; onShow: (id: string) => void };

export function missingOutputs(nodes: ApiNode[]) {
  return nodes.filter((n) => !n.parent_id && n.node_name === "subflow_output" && !n.in_ports?.Value);
}

/** Keeps the subflow as it is now under the next number. */
export function Publish({ id, store, onShow }: PublishProps) {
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
        <Icon name="publish" />
        {msg.publish.publish}
      </button>
      {open && <PublishDialog onShow={onShow} id={id} store={store} onClose={() => setOpen(false)} />}
    </>
  );
}

const names = (ports: SubflowPort[]) => ports.map((p) => p.name).join(", ") || "none";

function PublishDialog({ id, store, onShow, onClose }: PublishProps & { onClose: () => void }) {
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
      title={data ? (data.changed ? msg.publish.publishVersion(data.next_version) : msg.publish.versionIsUpTo(data.version?.number)) : msg.publish.publish}
      submit={untested.length ? msg.publish.publishAnyway : msg.publish.publish}
      blocked={!ready || store.running || store.invalid || store.saveState !== "saved"}
      onClose={onClose}
      onSubmit={async ({ note = "" }) => {
        if (!ready || store.running || !(await store.ready())) throw new Error(msg.publish.checkYourChangesBefore);
        const made = await api.publishSubflow(id, note, untested.length > 0);
        void queryClient.invalidateQueries({ queryKey: ["subflows"] });
        await queryClient.invalidateQueries({ queryKey: ["subflow-uses", id] });
        const behind = (await api.subflowUses(id).catch(() => [])).filter((u) => u.version < made.number).length;
        toast(
          behind
            ? msg.publish.publishedVersionAnOlder(made.number, behind === 1 ? msg.publish.onePlaceStillUses : msg.publish.placesStillUse(behind))
            : msg.publish.publishedVersion(made.number),
        );
      }}
    >
      {subflow.error && (
        <p className="error" role="alert">
          {errorText(subflow.error)}
        </p>
      )}
      {!data && !subflow.error && <p className="hint">{msg.publish.checkingTheSubflow}</p>}
      {data && !data.changed && <p>{msg.publish.nothingHasChangedSince}</p>}
      {problems.length > 0 && (
        <div role="alert">
          <p>{msg.publish.putThisRightFirst}</p>
          <ul className="publish-list">
            {problems.map((p) => (
              <li key={p} dir="auto">
                {p}
              </li>
            ))}
          </ul>
          {missingOutputs(store.nodes ?? []).map((node) => (
            <button key={node.id} type="button" className="button show-output" onClick={() => {
              onClose();
              onShow(node.id);
            }}>
              {msg.publish.showResultInputOn(nodeTitle(node))}
            </button>
          ))}
        </div>
      )}
      {untested.length > 0 && (
        <p className="todo-text" dir="auto">
          {msg.publish.notRunSuccessfullySince(untested.join(", "))}
        </p>
      )}
      {ready && (
        <>
          <p>{msg.publish.aVersionNeverChanges}</p>
          {data.left_out.length > 0 && (
            <p className="hint" dir="auto">
              {msg.publish.notIncludedAsIt(data.left_out.join(", "))}
            </p>
          )}
          <label className="field">
            {msg.publish.whatChanged} <small>{msg.publish.optional}</small>
            <textarea name="note" dir="auto" rows={2} maxLength={2000} autoFocus />
          </label>
        </>
      )}
      {!!data?.versions.length && (
        <details className="versions">
          <summary>{msg.publish.publishedVersions(data.versions.length)}</summary>
          <ol>
            {data.versions.map((v) => (
              <li key={v.number}>
                <strong>{msg.publish.version(v.number)}</strong> <small>{timeAgo(v.created_at)}</small>
                {v.note && <p dir="auto">{v.note}</p>}
                <small dir="auto">
                  {msg.publish.inputsOutputs(names(v.inputs), names(v.outputs))}
                </small>
              </li>
            ))}
          </ol>
        </details>
      )}
    </FormDialog>
  );
}
