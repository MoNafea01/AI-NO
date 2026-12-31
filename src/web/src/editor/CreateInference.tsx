import { msg } from "../i18n";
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
      title={msg.createInference.createInferenceFlow}
      submit={earlier ? msg.createInference.updateFlow : msg.createInference.createFlow}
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
          <legend>{msg.createInference.makeItOn}</legend>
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
              {there ? msg.createInference.theServerItAnswers : msg.createInference.thisComputerItAnswers}
            </label>
          ))}
        </fieldset>
      )}
      {error && (
        <p className="error" role="alert">
          {errorText(error)}
        </p>
      )}
      {!data && !error && <p className="hint">{msg.createInference.followingTheDataBack}</p>}
      {data && (
        <>
          <p>
            {msg.createInference.aFlowThatUses} {trainedThere ? msg.createInference.onTheServerAnd : msg.createInference.here} {msg.createInference.toAnswerNewData}
          </p>
          {toServer && !trainedThere && (
            <p className="hint">
              {msg.createInference.theServerGetsA}{" "}
              {data.takes_image ? msg.createInference.sampleImage : msg.createInference.sampleRow} {msg.createInference.asASampleAnd}
            </p>
          )}
          {data.keeps_rows.length > 0 && (
            <p className="todo-text">
              <bdi>{data.keeps_rows.join(", ")}</bdi> {msg.createInference.worksWithRowsOf}
            </p>
          )}
          {data.flows.length > 0 && (
            <label className="field">
              {msg.createInference.putItIn}
              <select value={into} onChange={(e) => setInto(e.target.value)}>
                <option value="">{msg.createInference.aNewFlow}</option>
                {data.flows.map((f) => (
                  <option key={f.id} value={f.id}>
                    {msg.createInference.madeBefore(f.name)}
                  </option>
                ))}
              </select>
            </label>
          )}
          {earlier ? (
            <>
              <p className="hint">
                {msg.createInference.whatWasTrainedIs}
              </p>
              {earlier.missing.length > 0 && (
                <p className="todo-text">
                  {msg.createInference.thatFlowDoesNot} <bdi>{earlier.missing.join(", ")}</bdi>{msg.createInference.andUpdatingItDoes}
                </p>
              )}
            </>
          ) : (
            <>
              <NameField value={name} />
              <div className="future-ports">
                <h3>{msg.createInference.whatItHas}</h3>
                <ul>
                  <li>
                    <span>{msg.createInference.request}</span>
                    <small dir="auto">
                      {data.takes_image
                        ? msg.createInference.anImageWithA
                        : data.columns.length
                          ? msg.createInference.columnsWithASample(data.columns.length)
                          : msg.createInference.withoutColumnsYet}
                    </small>
                  </li>
                  {data.trained.map((t) => (
                    <li key={t}>
                      <bdi>{t}</bdi>
                      <small>{msg.createInference.aCopyOfWhat}</small>
                    </li>
                  ))}
                  {data.steps.map((step, i) => (
                    <li key={i}>
                      <bdi>{step}</bdi>
                    </li>
                  ))}
                </ul>
                {data.left_out.length > 0 && <h3>{msg.createInference.whatIsLeftOut}</h3>}
                <ul>
                  {data.left_out.map((n, i) => (
                    <li key={i}>
                      <bdi>{n.name}</bdi>
                      <small className={n.open ? "todo-text" : undefined}>{n.reason}</small>
                    </li>
                  ))}
                </ul>
              </div>
              <p className="hint">{msg.createInference.checkTheFlowAnd}</p>
            </>
          )}
        </>
      )}
    </FormDialog>
  );
}
