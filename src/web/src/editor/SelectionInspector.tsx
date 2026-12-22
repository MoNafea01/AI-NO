import { useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { api, type ApiNode } from "../api";
import { isSubflow, nodeTitle } from "../graph";
import { ProjectFields } from "../Projects";
import { FormDialog, useToast } from "../ui";
import type { WorkflowStore } from "./useWorkflow";

/** Several nodes at once. */
export function SelectionInspector(props: {
  nodes: ApiNode[];
  store: WorkflowStore;
  /** The canvas is a subflow itself. */
  inSubflow: boolean;
  onShow: (id: string) => void;
}) {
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
        <button className="button quiet danger-text" onClick={() => store.remove(nodes.map((n) => n.id))}>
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
          <p className="hint">
            What the nodes take from outside becomes its inputs, and what others take from them its outputs. What
            they computed is used again in the next run.
          </p>
        </FormDialog>
      )}
    </aside>
  );
}
