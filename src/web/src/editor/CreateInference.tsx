import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { useNavigate } from "react-router";
import { api as here, serverApi } from "../api";
import { errorText, FormDialog } from "../ui";
import { SERVER_FLOWS } from "../where";
import { NameField } from "./Saved";
import type { WorkflowStore } from "./useWorkflow";

/** The nodes that a draft can start from: what predicts, and what was trained. */
export const CAN_START_INFERENCE = ["predictor", "model_fitter", "nn_fitter"];

/** Makes the first draft of an inference flow, or gives one made before the results of a new training. */
export function CreateInference({ nodeId, name, store, onClose }: {
  nodeId: string;
  /** What to call it at first. */
  name: string;
  store: WorkflowStore;
  onClose: () => void;
}) {
  // It is made where the results are.
  const onServer = store.place === "there";
  const api = onServer ? serverApi : here;
  const [into, setInto] = useState("");
  const queryClient = useQueryClient();
  const navigate = useNavigate();
  const { data, error } = useQuery({
    queryKey: ["inference-draft", nodeId],
    queryFn: async () => {
      await store.settled();
      return api.inferenceDraft(store.pid, store.wid, nodeId);
    },
    gcTime: 0,
    retry: false,
    refetchOnWindowFocus: false,
  });
  const earlier = data?.flows.find((f) => f.id === into);

  return (
    <FormDialog
      title="Create inference flow"
      submit={earlier ? "Update flow" : "Create flow"}
      blocked={!data}
      onClose={onClose}
      onSubmit={async (values) => {
        const flow = earlier
          ? await api.updateInference(store.pid, store.wid, nodeId, earlier.id)
          : await api.inferenceFromTraining(store.pid, store.wid, nodeId, values.name!.trim());
        for (const key of ["inference", "trained", "nodes", "results", "project-nodes"]) {
          void queryClient.invalidateQueries({ queryKey: [key] });
        }
        navigate(`${onServer ? SERVER_FLOWS : "/inference"}/${flow.id}`);
      }}
    >
      {error && (
        <p className="error" role="alert">
          {errorText(error)}
        </p>
      )}
      {!data && !error && <p className="hint">Following the data back to where it was loaded…</p>}
      {data && (
        <>
          <p>
            A flow that uses what was trained {onServer ? "on the server, and is on the server too," : "here"} to answer new
            data. This workflow stays as it is.
          </p>
          {data.flows.length > 0 && (
            <label className="field">
              Put it in
              <select value={into} onChange={(e) => setInto(e.target.value)}>
                <option value="">A new flow</option>
                {data.flows.map((f) => (
                  <option key={f.id} value={f.id}>
                    {f.name}, made before
                  </option>
                ))}
              </select>
            </label>
          )}
          {earlier ? (
            <>
              <p className="hint">
                What was trained is replaced, and the Request changes if the training now takes another image size or other
                columns. The nodes and cables of that flow stay as they are.
              </p>
              {earlier.missing.length > 0 && (
                <p className="todo-text">
                  That flow does not use <bdi>{earlier.missing.join(", ")}</bdi>, and updating it does not add it.
                </p>
              )}
            </>
          ) : (
            <>
              <NameField value={name} />
              <div className="future-ports">
                <h3>What it has</h3>
                <ul>
                  <li>
                    <span>Request</span>
                    <small dir="auto">
                      {data.takes_image
                        ? "An image, with a sample"
                        : data.columns.length
                          ? `${data.columns.length} columns, with a sample row`
                          : "Without columns yet"}
                    </small>
                  </li>
                  {data.trained.map((t) => (
                    <li key={t}>
                      <bdi>{t}</bdi>
                      <small>A copy of what was trained</small>
                    </li>
                  ))}
                  {data.steps.map((step, i) => (
                    <li key={i}>
                      <bdi>{step}</bdi>
                    </li>
                  ))}
                </ul>
                {data.left_out.length > 0 && <h3>What is left out</h3>}
                <ul>
                  {data.left_out.map((n, i) => (
                    <li key={i}>
                      <bdi>{n.name}</bdi>
                      <small className={n.open ? "todo-text" : undefined}>{n.reason}</small>
                    </li>
                  ))}
                </ul>
              </div>
              <p className="hint">Check the flow and try it before you use its answers.</p>
            </>
          )}
        </>
      )}
    </FormDialog>
  );
}
