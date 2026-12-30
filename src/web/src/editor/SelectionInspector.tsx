import { Icon } from "../icons";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { type ApiNode } from "../api";
import { useApi } from "../where";
import { isSubflow, nodeTitle } from "../graph";
import { ProjectFields } from "../Projects";
import { errorText, FormDialog, useToast } from "../ui";
import type { WorkflowStore } from "./useWorkflow";

/** Several nodes at once. */
export function SelectionInspector(props: {
  nodes: ApiNode[];
  store: WorkflowStore;
  /** The canvas is a subflow or an inference flow, which cannot use one. */
  inSubflow: boolean;
  onShow: (id: string) => void;
}) {
  const api = useApi();
  const { nodes, store } = props;
  const [saving, setSaving] = useState(false);
  const queryClient = useQueryClient();
  const toast = useToast();
  const hasSubflow = nodes.some(isSubflow);

  return (
    <aside className="inspector" aria-label="Selected nodes">
      <header>
        <h2>{nodes.length} nodes selected</h2>
        <p dir="auto">{nodes.map(nodeTitle).join(", ")}</p>
      </header>
      {!props.inSubflow && (
        <section>
          <button className="button primary" disabled={store.running || hasSubflow} onClick={() => setSaving(true)}>
            <Icon name="subflows" />
            Save as subflow
          </button>
          <p className="hint after-button">
            {hasSubflow
              ? "A subflow can't be put in another subflow yet. Leave it out of the selection."
              : "One node that does what these do, to use in any workflow."}
          </p>
        </section>
      )}
      <footer>
        <button className="button quiet danger-text" disabled={nodes.some((n) => store.locked.has(n.id))} onClick={() => store.remove(nodes.map((n) => n.id))}>
          <Icon name="trash" />
          Delete {nodes.length} nodes
        </button>
      </footer>

      {saving && (
        <FormDialog
          title="Save as subflow"
          submit="Save subflow"
          onClose={() => setSaving(false)}
          onSubmit={async (values) => {
            await store.settled();
            const subflow = await api.subflowFromNodes(store.pid, store.wid, {
              name: values.name!.trim(),
              description: values.description ?? "",
              node_ids: nodes.map((n) => n.id),
              replace: values.replace === "on",
            });
            void queryClient.invalidateQueries({ queryKey: ["subflows"] });
            if (subflow.node_id) {
              await store.reload();
              setTimeout(() => props.onShow(subflow.node_id!), 100); // once its card is there
            }
            toast(`Saved ${subflow.name}. It is under Subflows in the Saved tab`);
          }}
        >
          <ProjectFields />
          <label className="field check">
            <input type="checkbox" name="replace" defaultChecked />
            <span>
              Use it here in place of these nodes
              <small>Otherwise they stay as they are, and the subflow is only saved.</small>
            </span>
          </label>
          <FuturePortList ids={nodes.map((n) => n.id)} store={store} />
          <p className="hint">What the nodes computed is used again in the next run.</p>
        </FormDialog>
      )}
    </aside>
  );
}

/** What the subflow would take and give, with the reason for each. */
function FuturePortList({ ids, store }: { ids: string[]; store: WorkflowStore }) {
  const api = useApi();
  const { data, error } = useQuery({
    queryKey: ["future-ports", store.wid, ids],
    queryFn: async () => {
      await store.settled();
      return api.subflowPorts(store.pid, store.wid, ids);
    },
    gcTime: 0,
    refetchOnWindowFocus: false,
  });
  if (error) {
    return (
      <p className="error" role="alert">
        {errorText(error)}
      </p>
    );
  }
  if (!data) return <p className="hint">Checking its inputs and outputs…</p>;
  return (
    <div className="future-ports">
      <h3>Inputs</h3>
      {!data.inputs.length && <p className="hint">None: these nodes take nothing from outside.</p>}
      <ul>
        {data.inputs.map((p) => (
          <li key={p.name}>
            <bdi>{p.name}</bdi>
            {p.source && (
              <small>
                from <bdi>{p.source}</bdi>
              </small>
            )}
          </li>
        ))}
      </ul>
      <h3>Outputs</h3>
      <ul>
        {data.outputs.map((p) => (
          <li key={p.name}>
            <bdi>{p.name}</bdi>
            <small>
              {p.used_by.length ? (
                <>
                  used by <bdi>{p.used_by.join(", ")}</bdi>
                </>
              ) : (
                <>
                  result of <bdi>{p.source}</bdi>
                </>
              )}
            </small>
          </li>
        ))}
      </ul>
      {data.outputs.some((p) => p.used_by.length) && (
        <p className="hint">An output that a node outside uses goes away if you select that node too.</p>
      )}
    </div>
  );
}
