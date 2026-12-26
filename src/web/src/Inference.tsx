import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link, useNavigate } from "react-router";
import { api, type InferenceFlow } from "./api";
import { DeleteProject, Home, ProjectFields, Schematic } from "./Projects";
import { errorText, FormDialog, Menu } from "./ui";

/** The flows that use what was trained. */
export function Inference() {
  const flows = useQuery({ queryKey: ["inference"], queryFn: api.inferenceFlows });
  const queryClient = useQueryClient();
  const navigate = useNavigate();
  const [creating, setCreating] = useState(false);
  const refresh = () => void queryClient.invalidateQueries({ queryKey: ["inference"] });

  return (
    <Home
      actions={
        <button className="button primary" onClick={() => setCreating(true)}>
          New inference flow
        </button>
      }
    >
      {flows.error && (
        <p className="error" role="alert">
          {errorText(flows.error)}{" "}
          <button className="link" onClick={() => flows.refetch()}>
            Try again
          </button>
        </p>
      )}
      {flows.data && !flows.data.length && (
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
      <ul className="project-grid">
        {flows.data?.map((f) => <FlowCard key={f.id} flow={f} onChanged={refresh} />)}
      </ul>

      {creating && (
        <FormDialog
          title="New inference flow"
          submit="Create inference flow"
          onClose={() => setCreating(false)}
          onSubmit={async ({ name = "", description }) => {
            const flow = await api.createInference(name.trim(), description);
            refresh();
            navigate(`/inference/${flow.id}`);
          }}
        >
          <ProjectFields />
        </FormDialog>
      )}
    </Home>
  );
}

function FlowCard({ flow, onChanged }: { flow: InferenceFlow; onChanged: () => void }) {
  const [dialog, setDialog] = useState<"edit" | "delete" | null>(null);
  const nodes = useQuery({ queryKey: ["project-nodes", flow.id], queryFn: () => api.projectNodes(flow.id) });
  return (
    <li className="project-card">
      <Link to={`/inference/${flow.id}`}>
        <Schematic nodes={nodes.data ?? []} />
        <strong dir="auto" title={flow.name}>{flow.name}</strong>
        {flow.description && <p dir="auto">{flow.description}</p>}
        <small>{flow.version ? `Version ${flow.version}${flow.running === null ? "" : flow.running ? " · On" : " · Stopped"}` : "Not published yet"}</small>
      </Link>
      <Menu
        label={`Actions for ${flow.name}`}
        items={[
          { label: "Rename", run: () => setDialog("edit") },
          { label: "Delete", run: () => setDialog("delete"), danger: true },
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
