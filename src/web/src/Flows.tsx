import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link, useNavigate } from "react-router";
import { api, type Flow } from "./api";
import { DeleteProject, Home, ProjectFields, Schematic } from "./Projects";
import { CopyFlow } from "./editor/CopyFlow";
import { refreshWorkflows } from "./editor/FlowUses";
import { errorText, FormDialog, Menu } from "./ui";

const count = (n: number, word: string) => `${n} ${n === 1 ? word : `${word}s`}`;

export function Flows() {
  const flows = useQuery({ queryKey: ["flows"], queryFn: api.flows });
  const queryClient = useQueryClient();
  const navigate = useNavigate();
  const [creating, setCreating] = useState(false);
  const refresh = () => void queryClient.invalidateQueries({ queryKey: ["flows"] });

  return (
    <Home
      actions={
        <button className="button primary" onClick={() => setCreating(true)}>
          New flow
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
          <h2>Keep steps you repeat in one place</h2>
          <p>
            A flow is a group of nodes with its own inputs and outputs, such as cleaning a table and training a
            model on it. Build it once, try it here, then publish it.
          </p>
          <button className="button primary" onClick={() => setCreating(true)}>
            Make a flow
          </button>
        </section>
      )}
      <ul className="project-grid">
        {flows.data?.map((f) => <FlowCard key={f.id} flow={f} onChanged={refresh} />)}
      </ul>

      {creating && (
        <FormDialog
          title="New flow"
          submit="Create flow"
          onClose={() => setCreating(false)}
          onSubmit={async ({ name = "", description }) => {
            const flow = await api.createFlow(name.trim(), description);
            refresh();
            navigate(`/projects/${flow.id}`);
          }}
        >
          <ProjectFields />
        </FormDialog>
      )}
    </Home>
  );
}

/** What deleting the flow leaves where it is used. */
function UsedIn({ id }: { id: string }) {
  const uses = useQuery({ queryKey: ["flow-uses", id], queryFn: () => api.flowUses(id), staleTime: 0 });
  if (!uses.data?.length) return null;
  const places = [...new Set(uses.data.map((u) => `${u.project} / ${u.workflow}`))];
  return (
    <span className="used-in">
      It is used in <span dir="auto">{places.join(", ")}</span>. Its nodes stay there as ordinary nodes, and keep
      working.
    </span>
  );
}

function FlowCard({ flow, onChanged }: { flow: Flow; onChanged: () => void }) {
  const [dialog, setDialog] = useState<"edit" | "copy" | "delete" | null>(null);
  const nodes = useQuery({ queryKey: ["project-nodes", flow.id], queryFn: () => api.projectNodes(flow.id) });
  const { version } = flow;
  const queryClient = useQueryClient();
  return (
    <li className="project-card">
      <Link to={`/projects/${flow.id}`}>
        <Schematic nodes={nodes.data ?? []} />
        <strong dir="auto">{flow.name}</strong>
        {flow.description && <p dir="auto">{flow.description}</p>}
        <small>
          {version
            ? `Version ${version.number}, ${count(version.inputs.length, "input")}, ${count(version.outputs.length, "output")}`
            : "Not published yet"}
        </small>
      </Link>
      <Menu
        label={`Actions for ${flow.name}`}
        items={[
          { label: "Rename", run: () => setDialog("edit") },
          { label: "Make a copy…", run: () => setDialog("copy") },
          { label: "Delete", run: () => setDialog("delete"), danger: true },
        ]}
      />
      {dialog === "edit" && (
        <FormDialog
          title="Rename flow"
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
      {dialog === "copy" && <CopyFlow flow={flow} onClose={() => setDialog(null)} />}
      {dialog === "delete" && (
        <DeleteProject
          project={flow}
          what="flow"
          onClose={() => setDialog(null)}
          onDeleted={() => {
            onChanged();
            refreshWorkflows(queryClient);
          }}
        >
          Its versions, results and uploaded files are deleted too. This can't be undone.
          <UsedIn id={flow.id} />
        </DeleteProject>
      )}
    </li>
  );
}
