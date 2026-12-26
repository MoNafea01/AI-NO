import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { useNavigate } from "react-router";
import { api, serverApi } from "../api";
import { useSync } from "../Sync";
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
  const serverServes = useSync()?.server_serves ?? false;
  const trainedThere = store.place === "there";
  // What was trained on the server stays there. The rest goes where the user wants it.
  const [toServer, setToServer] = useState(serverServes);
  const onServer = trainedThere || toServer;
  const calls = trainedThere
    ? { draft: serverApi.inferenceDraft, create: serverApi.inferenceFromTraining, update: serverApi.updateInference }
    : toServer
      ? { draft: api.draftFromHere, create: api.inferenceFromHere, update: api.updateFromHere }
      : { draft: api.inferenceDraft, create: api.inferenceFromTraining, update: api.updateInference };
  const [into, setInto] = useState("");
  const queryClient = useQueryClient();
  const navigate = useNavigate();
  const { data, error } = useQuery({
    queryKey: ["inference-draft", nodeId, onServer],
    queryFn: async () => {
      await store.settled();
      return calls.draft(store.pid, store.wid, nodeId);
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
          ? await calls.update(store.pid, store.wid, nodeId, earlier.id)
          : await calls.create(store.pid, store.wid, nodeId, values.name!.trim());
        for (const key of ["inference", "trained", "nodes", "results", "project-nodes"]) {
          void queryClient.invalidateQueries({ queryKey: [key] });
        }
        navigate(`${onServer ? SERVER_FLOWS : "/inference"}/${flow.id}`);
      }}
    >
      {!trainedThere && (serverServes || toServer) && (
        <fieldset className="choices">
          <legend>Make it on</legend>
          {[true, false].map((there) => (
            <label key={String(there)}>
              <input
                type="radio"
                name="where"
                checked={toServer === there}
                onChange={() => {
                  setToServer(there);
                  setInto("");
                }}
              />
              {there ? "The server. It answers also while AI-NO is closed here" : "This computer. It answers while AI-NO is open"}
            </label>
          ))}
        </fieldset>
      )}
      {error && (
        <p className="error" role="alert">
          {errorText(error)}
        </p>
      )}
      {!data && !error && <p className="hint">Following the data back to where it was loaded…</p>}
      {data && (
        <>
          <p>
            A flow that uses what was trained {trainedThere ? "on the server, and is on the server too," : "here"} to answer
            new data. This workflow stays as it is.
          </p>
          {toServer && !trainedThere && (
            <p className="hint">
              The server gets a copy of what was trained, the names of the columns and classes, one{" "}
              {data.takes_image ? "image" : "row"} as a sample, and fingerprints of the rows it learned from, to tell which
              examples it has seen. Your data file is not sent.
            </p>
          )}
          {data.keeps_rows.length > 0 && (
            <p className="todo-text">
              <bdi>{data.keeps_rows.join(", ")}</bdi> works with rows of the training data that it keeps, so those go to
              the server too.
            </p>
          )}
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
