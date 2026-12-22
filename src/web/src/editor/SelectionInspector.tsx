import { useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { api, type ApiNode } from "../api";
import { isFlow, nodeTitle } from "../graph";
import { ProjectFields } from "../Projects";
import { FormDialog, useToast } from "../ui";
import type { WorkflowStore } from "./useWorkflow";

/** Several nodes at once. */
export function SelectionInspector(props: {
  nodes: ApiNode[];
  store: WorkflowStore;
  /** The canvas is a flow itself. */
  inFlow: boolean;
  onShow: (id: string) => void;
}) {
  const { nodes, store } = props;
  const [saving, setSaving] = useState(false);
  const queryClient = useQueryClient();
  const toast = useToast();
  const hasFlow = nodes.some(isFlow);

  return (
    <aside className="inspector" aria-label="Selected nodes">
      <header>
        <h2>{nodes.length} nodes selected</h2>
        <p dir="auto">{nodes.map(nodeTitle).join(", ")}</p>
      </header>
      {!props.inFlow && (
        <section>
          <button className="button primary" disabled={store.running || hasFlow} onClick={() => setSaving(true)}>
            Save as flow
          </button>
          <p className="hint after-button">
            {hasFlow
              ? "A flow can't be put in another flow yet. Leave it out of the selection."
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
          title="Save as flow"
          submit="Save flow"
          onClose={() => setSaving(false)}
          onSubmit={async (values) => {
            await store.settled();
            const flow = await api.flowFromNodes(store.pid, store.wid, {
              name: values.name!.trim(),
              description: values.description ?? "",
              node_ids: nodes.map((n) => n.id),
              replace: values.replace === "on",
            });
            void queryClient.invalidateQueries({ queryKey: ["flows"] });
            if (flow.node_id) {
              await store.reload();
              setTimeout(() => props.onShow(flow.node_id!), 100); // once its card is there
            }
            toast(`Saved ${flow.name}. It is under Flows in the Saved tab`);
          }}
        >
          <ProjectFields />
          <label className="field check">
            <input type="checkbox" name="replace" defaultChecked />
            Use it here in place of these nodes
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
