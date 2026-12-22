import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router";
import { api, type ApiNode } from "../api";
import { flowParts, nodeTitle, outdated, portLabel } from "../graph";
import { FormDialog, useToast } from "../ui";
import { OutputView, TitleInput } from "./Inspector";
import { WORDS } from "./NodeCard";
import type { WorkflowStore } from "./useWorkflow";

/** A flow used in this workflow: what it gave, how each of its nodes did, and the ways to change it. */
export function FlowInspector(props: { node: ApiNode; store: WorkflowStore; onDuplicate: () => void }) {
  const { node, store } = props;
  const [unpacking, setUnpacking] = useState(false);
  const toast = useToast();
  const flows = useQuery({ queryKey: ["flows"], queryFn: api.flows });
  const { inputs, outputs, steps } = flowParts(store.nodes ?? []).get(node.id)!;
  const old = outdated(store.nodes ?? []);
  const title = nodeTitle(node);
  const flowId = String(node.params?.flow_id);
  const original = flows.data?.find((f) => f.id === flowId);
  const open = inputs.filter((n) => !n.in_ports?.Value).map((n) => portLabel(nodeTitle(n)));

  return (
    <aside className="inspector" aria-label="Selected flow">
      <header>
        <TitleInput title={title} onChange={(name) => store.patch(node.id, { displayed_name: name })} />
        <small dir="auto">
          {original && original.name !== title ? `${original.name}, version ` : "Flow, version "}
          {String(node.params?.version)}
        </small>
        {original?.description && <p dir="auto">{original.description}</p>}
      </header>

      {open.length > 0 && (
        <p className="todo-text" dir="auto">
          Needs {open.join(", ")}. Drag a cable from another node's output to the matching input.
        </p>
      )}

      <section>
        <h3>Nodes in it</h3>
        <ul className="flow-steps">
          {steps.map((n) => {
            const error = n.status === "failed" || n.status === "skipped" ? store.results.get(n.id)?.error : null;
            return (
              <li key={n.id}>
                <div>
                  <span dir="auto">{nodeTitle(n)}</span>
                  <small>{n.status === "completed" && old.has(n.id) ? "Changed, run again" : WORDS[n.status]}</small>
                </div>
                {error && (
                  <p className="error" dir="auto">
                    {error}
                  </p>
                )}
              </li>
            );
          })}
        </ul>
        {original ? (
          <p className="hint">
            To change these for every workflow, <Link to={`/projects/${flowId}`}>open the flow</Link> and publish a new
            version.
          </p>
        ) : (
          flows.data && <p className="hint">The flow it came from was deleted. This one keeps working.</p>
        )}
      </section>

      {outputs.some((n) => store.results.get(n.id)?.outputs.length) && (
        <section>
          <h3>Result</h3>
          {outputs.map((n) => {
            const result = store.results.get(n.id);
            return result?.outputs.map((o) => (
              <div key={`${n.id}/${o.item ?? ""}`} className={n.status === "completed" && !old.has(n.id) ? undefined : "old-result"}>
                <OutputView output={o} name={o.item === undefined ? nodeTitle(n) : `${nodeTitle(n)} ${o.item + 1}`} />
              </div>
            ));
          })}
        </section>
      )}

      <footer>
        <button className="button" disabled={store.running} onClick={() => void store.start([node.id])}>
          Run from here
        </button>
        <button className="button quiet" disabled={store.running} onClick={() => setUnpacking(true)}>
          Edit in this workflow
        </button>
        <button className="button quiet" onClick={props.onDuplicate}>
          Duplicate
        </button>
        <button className="button quiet danger-text" onClick={() => store.remove([node.id])}>
          Delete
        </button>
      </footer>

      {unpacking && (
        <FormDialog
          title={`Edit ${title} in this workflow?`}
          submit="Edit here"
          onClose={() => setUnpacking(false)}
          onSubmit={async () => {
            await store.settled();
            await api.unpackFlow(node.id);
            await store.reload();
            toast(`The nodes of ${title} are now part of this workflow`);
          }}
        >
          <p>
            Its nodes become ordinary nodes here, with their connections and results. They no longer follow the flow, so
            new versions of it won't reach them. The flow itself doesn't change.
          </p>
        </FormDialog>
      )}
    </aside>
  );
}
