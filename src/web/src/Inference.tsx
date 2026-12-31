import { msg } from "./i18n";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link, useNavigate } from "react-router";
import { api, type InferenceFlow, serverApi } from "./api";
import { Icon } from "./icons";
import { useMe } from "./Profile";
import { usePublic } from "./editor/PublicAddress";
import { DeleteProject, ListPage, ProjectFields, Schematic } from "./Projects";
import { useSync } from "./Sync";
import { errorText, FormDialog, Menu } from "./ui";
import { OnServer, SERVER_FLOWS, useApi, useFlowPlace } from "./where";

/** The flows that use what was trained. In the local edition those on the server come first. */
export function Inference() {
  const queryClient = useQueryClient();
  const navigate = useNavigate();
  const [creating, setCreating] = useState(false);
  const serves = useSync()?.server_serves ?? false;
  const { data } = useFlows(false);

  return (
    <ListPage
      title={msg.inference.inference}
      actions={
        <button className="button primary" onClick={() => setCreating(true)}>
          <Icon name="plus" />
          {msg.inference.newInferenceFlow}
        </button>
      }
    >
      {serves && (
        <OnServer>
          <section className="flows-of">
            <h2>{msg.inference.onTheServer}</h2>
            <Flows empty={msg.inference.nothingHereYetIn} />
          </section>
        </OnServer>
      )}
      {serves ? (
        <section className="flows-of">
          <h2>{msg.inference.onThisComputer}</h2>
          <Flows empty={msg.inference.flowsHereAnswerPrograms} />
        </section>
      ) : (
        <>
          <WhyNotThere />
          {data && !data.length && (
            <section className="first-project">
              <h2>{msg.inference.useWhatYouTrained}</h2>
              <p>
                {msg.inference.anInferenceFlowTakes}
              </p>
              <button className="button primary" onClick={() => setCreating(true)}>
                {msg.inference.makeAnInferenceFlow}
              </button>
            </section>
          )}
          <Flows />
        </>
      )}

      {creating && (
        <FormDialog
          title={msg.inference.newInferenceFlow}
          submit={msg.inference.createInferenceFlow}
          onClose={() => setCreating(false)}
          onSubmit={async ({ name = "", description, where }) => {
            const there = where === "server";
            const flow = await (there ? serverApi : api).createInference(name.trim(), description);
            void queryClient.invalidateQueries({ queryKey: ["inference"] });
            navigate(`${there ? SERVER_FLOWS : "/inference"}/${flow.id}`);
          }}
        >
          <ProjectFields />
          {serves && (
            <fieldset className="choices">
              <legend>{msg.inference.makeItOn}</legend>
              <label>
                <input type="radio" name="where" value="server" defaultChecked />
                {msg.inference.theServerItUses}
              </label>
              <label>
                <input type="radio" name="where" value="here" />
                {msg.inference.thisComputerItUses}
              </label>
            </fieldset>
          )}
        </FormDialog>
      )}
    </ListPage>
  );
}

/** Somebody who is signed in may look for the flows of the server. */
function WhyNotThere() {
  const sync = useSync();
  const offline = useMe()?.offline;
  if (!sync?.signed_in) return null;
  if (offline) return <p className="hint">{msg.inference.youWorkOfflineThe}</p>;
  if (sync.error) return <p className="hint">{msg.inference.theServerCantBe(sync.error)}</p>;
  // Until it was asked once, nothing is known about it.
  if (!sync.server_compute) return null;
  return <p className="hint">{msg.inference.yourServerDoesntRun}</p>;
}

function useFlows(there: boolean) {
  const { inferenceFlows } = there ? serverApi : api;
  return useQuery({ queryKey: ["inference", there ? "server" : "here"], queryFn: inferenceFlows });
}

function Flows({ empty }: { empty?: string }) {
  const flows = useFlows(useApi() === serverApi);
  const queryClient = useQueryClient();
  return (
    <>
      {flows.isPending && <p role="status">{msg.inference.loadingInferenceFlows}</p>}
      {flows.error && (
        <p className="error" role="alert">
          {errorText(flows.error)}{" "}
          <button className="link" onClick={() => flows.refetch()}>
            {msg.inference.tryAgain}
          </button>
        </p>
      )}
      {empty && flows.data?.length === 0 && <p className="hint">{empty}</p>}
      <ul className="project-grid">
        {flows.data?.map((f) => (
          <FlowCard key={f.id} flow={f} onChanged={() => void queryClient.invalidateQueries({ queryKey: ["inference"] })} />
        ))}
      </ul>
    </>
  );
}

function FlowCard({ flow, onChanged }: { flow: InferenceFlow; onChanged: () => void }) {
  const api = useApi();
  const { path } = useFlowPlace();
  const [dialog, setDialog] = useState<"edit" | "delete" | null>(null);
  const nodes = useQuery({ queryKey: ["project-nodes", flow.id], queryFn: () => api.projectNodes(flow.id) });
  const isPublic = flow.id in (usePublic()?.flows ?? {});
  return (
    <li className="project-card">
      <Link to={`${path}/${flow.id}`}>
        <Schematic nodes={nodes.data ?? []} />
        <strong dir="auto" title={flow.name}>{flow.name}</strong>
        {flow.description && <p dir="auto">{flow.description}</p>}
        <small>{flow.version ? msg.inference.version(flow.version, flow.running === null ? "" : flow.running ? (isPublic ? msg.inference.public : msg.inference.on) : msg.inference.stopped) : msg.inference.notPublishedYet}</small>
      </Link>
      <Menu
        label={msg.inference.actionsFor(flow.name)}
        items={[
          { label: msg.inference.rename, icon: "pencil", run: () => setDialog("edit") },
          { label: msg.inference.deleteText, icon: "trash", run: () => setDialog("delete"), danger: true },
        ]}
      />
      {dialog === "edit" && (
        <FormDialog
          title={msg.inference.renameInferenceFlow}
          submit={msg.inference.save}
          onClose={() => setDialog(null)}
          onSubmit={async ({ name = "", description }) => {
            await api.updateProject(flow.id, { name: name.trim(), description });
            onChanged();
          }}
        >
          <ProjectFields project={flow} />
        </FormDialog>
      )}
      {dialog === "delete" && (
        <DeleteProject project={flow} what={msg.inference.inferenceFlow} onClose={() => setDialog(null)} onDeleted={onChanged}>
          {msg.inference.itsPublishedVersionsAre}
        </DeleteProject>
      )}
    </li>
  );
}
