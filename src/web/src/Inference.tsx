import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link, useNavigate } from "react-router";
import { api, type InferenceFlow, serverApi } from "./api";
import { Icon } from "./icons";
import { useMe } from "./Profile";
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
      title="Inference"
      actions={
        <button className="button primary" onClick={() => setCreating(true)}>
          <Icon name="plus" />
          New inference flow
        </button>
      }
    >
      {serves && (
        <OnServer>
          <section className="flows-of">
            <h2>On the server</h2>
            <Flows empty="Nothing here yet. In a project, choose to run on the server, then select what was trained and choose Create inference flow." />
          </section>
        </OnServer>
      )}
      {serves ? (
        <section className="flows-of">
          <h2>On this computer</h2>
          <Flows empty="Flows here answer programs on this computer, while AI-NO is open." />
        </section>
      ) : (
        <>
          <WhyNotThere />
          {data && !data.length && (
            <section className="first-project">
              <h2>Use what you trained</h2>
              <p>
                An inference flow takes new data, prepares it as in the training, and gives the model's answer. Nothing is
                trained in it. First save a trained model in a project, then build the flow here and try it.
              </p>
              <button className="button primary" onClick={() => setCreating(true)}>
                Make an inference flow
              </button>
            </section>
          )}
          <Flows />
        </>
      )}

      {creating && (
        <FormDialog
          title="New inference flow"
          submit="Create inference flow"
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
              <legend>Make it on</legend>
              <label>
                <input type="radio" name="where" value="server" defaultChecked />
                The server. It uses what was trained there, and answers also while AI-NO is closed here
              </label>
              <label>
                <input type="radio" name="where" value="here" />
                This computer. It uses what was trained here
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
  if (offline) return <p className="hint">You work offline. The flows on your server are shown when you are online.</p>;
  if (sync.error) return <p className="hint">The server can't be asked for its flows now. {sync.error}</p>;
  // Until it was asked once, nothing is known about it.
  if (!sync.server_compute) return null;
  return <p className="hint">Your server doesn't run models, so inference flows are on this computer.</p>;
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
      {flows.isPending && <p role="status">Loading inference flows...</p>}
      {flows.error && (
        <p className="error" role="alert">
          {errorText(flows.error)}{" "}
          <button className="link" onClick={() => flows.refetch()}>
            Try again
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
  return (
    <li className="project-card">
      <Link to={`${path}/${flow.id}`}>
        <Schematic nodes={nodes.data ?? []} />
        <strong dir="auto" title={flow.name}>{flow.name}</strong>
        {flow.description && <p dir="auto">{flow.description}</p>}
        <small>{flow.version ? `Version ${flow.version}${flow.running === null ? "" : flow.running ? " · On" : " · Stopped"}` : "Not published yet"}</small>
      </Link>
      <Menu
        label={`Actions for ${flow.name}`}
        items={[
          { label: "Rename", icon: "pencil", run: () => setDialog("edit") },
          { label: "Delete", icon: "trash", run: () => setDialog("delete"), danger: true },
        ]}
      />
      {dialog === "edit" && (
        <FormDialog
          title="Rename inference flow"
          submit="Save"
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
        <DeleteProject project={flow} what="inference flow" onClose={() => setDialog(null)} onDeleted={onChanged}>
          Its published versions are deleted too. What was trained in your projects stays. This can't be undone.
        </DeleteProject>
      )}
    </li>
  );
}
