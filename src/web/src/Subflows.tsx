import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link, useNavigate } from "react-router";
import { api, type Subflow } from "./api";
import { Icon } from "./icons";
import { DeleteProject, ListPage, ProjectFields, Schematic } from "./Projects";
import { CopySubflow } from "./editor/CopySubflow";
import { refreshWorkflows } from "./editor/SubflowUses";
import { Elsewhere, SyncMark, useSyncItem } from "./Sync";
import { errorText, FormDialog, Menu } from "./ui";

const count = (n: number, word: string) => `${n} ${n === 1 ? word : `${word}s`}`;

export function Subflows() {
  const subflows = useQuery({ queryKey: ["subflows"], queryFn: api.subflows });
  const queryClient = useQueryClient();
  const navigate = useNavigate();
  const [creating, setCreating] = useState(false);
  const refresh = () => void queryClient.invalidateQueries({ queryKey: ["subflows"] });

  return (
    <ListPage
      title="Subflows"
      actions={
        <button className="button primary" onClick={() => setCreating(true)}>
          <Icon name="plus" />
          New subflow
        </button>
      }
    >
      {subflows.isPending && <p role="status">Loading subflows...</p>}
      {subflows.error && (
        <p className="error" role="alert">
          {errorText(subflows.error)}{" "}
          <button className="link" onClick={() => subflows.refetch()}>
            Try again
          </button>
        </p>
      )}
      {subflows.data && !subflows.data.length && (
        <section className="first-project">
          <h2>Keep steps you repeat in one place</h2>
          <p>
            A subflow is a group of nodes with its own inputs and outputs, such as cleaning a table and training a
            model on it. Build it once, try it here, then publish it.
          </p>
          <button className="button primary" onClick={() => setCreating(true)}>
            Make a subflow
          </button>
        </section>
      )}
      <ul className="project-grid">
        {subflows.data?.map((f) => <SubflowCard key={f.id} subflow={f} onChanged={refresh} />)}
      </ul>
      <Elsewhere kind="subflow" />

      {creating && (
        <FormDialog
          title="New subflow"
          submit="Create subflow"
          onClose={() => setCreating(false)}
          onSubmit={async ({ name = "", description }) => {
            const subflow = await api.createSubflow(name.trim(), description);
            refresh();
            navigate(`/subflows/${subflow.id}`);
          }}
        >
          <ProjectFields />
        </FormDialog>
      )}
    </ListPage>
  );
}

/** What deleting the subflow leaves where it is used. */
function UsedIn({ id }: { id: string }) {
  const uses = useQuery({ queryKey: ["subflow-uses", id], queryFn: () => api.subflowUses(id), staleTime: 0 });
  if (uses.isPending) return <span className="used-in" role="status">Checking where this subflow is used...</span>;
  if (uses.isError) return <span className="used-in" role="alert">Could not check where this subflow is used. <button type="button" className="link" onClick={() => void uses.refetch()}>Try again</button></span>;
  if (!uses.data?.length) return <span className="used-in">It is not used in any workflows.</span>;
  const places = [...new Set(uses.data.map((u) => `${u.project} / ${u.workflow}`))];
  return (
    <span className="used-in">
      It is used in <span dir="auto">{places.join(", ")}</span>. Its nodes stay there as ordinary nodes, and keep
      working.
    </span>
  );
}

export function DeleteSubflow(props: {
  subflow: { id: string; name: string };
  onClose: () => void;
  onDeleted: () => void;
}) {
  const queryClient = useQueryClient();
  return (
    <DeleteProject
      project={props.subflow}
      what="subflow"
      onClose={props.onClose}
      onDeleted={() => {
        props.onDeleted();
        refreshWorkflows(queryClient);
      }}
    >
      Its versions, results and uploaded files are deleted too. This can't be undone.
      <UsedIn id={props.subflow.id} />
    </DeleteProject>
  );
}

function SubflowCard({ subflow, onChanged }: { subflow: Subflow; onChanged: () => void }) {
  const [dialog, setDialog] = useState<"edit" | "copy" | "delete" | null>(null);
  const nodes = useQuery({ queryKey: ["project-nodes", subflow.id], queryFn: () => api.projectNodes(subflow.id) });
  const { version } = subflow;
  const sync = useSyncItem(subflow, "subflow");
  return (
    <li className="project-card">
      <Link to={`/subflows/${subflow.id}`}>
        <Schematic nodes={nodes.data ?? []} />
        <strong dir="auto" title={subflow.name}>{subflow.name}</strong>
        {subflow.description && <p dir="auto">{subflow.description}</p>}
        <small>
          {version
            ? `Version ${version.number}, ${count(version.inputs.length, "input")}, ${count(version.outputs.length, "output")}`
            : "Not published yet"}
        </small>
      </Link>
      <Menu
        label={`Actions for ${subflow.name}`}
        items={[
          { label: "Rename", icon: "pencil", run: () => setDialog("edit") },
          { label: "Make a copy…", icon: "copy", run: () => setDialog("copy") },
          ...sync.items,
          { label: "Delete", icon: "trash", run: () => setDialog("delete"), danger: true },
        ]}
      />
      <SyncMark project={subflow} />
      {sync.dialog}
      {dialog === "edit" && (
        <FormDialog
          title="Rename subflow"
          submit="Save"
          onClose={() => setDialog(null)}
          onSubmit={async ({ name = "", description }) => {
            await api.updateProject(subflow.id, { name: name.trim(), description });
            onChanged();
          }}
        >
          <ProjectFields project={subflow} />
        </FormDialog>
      )}
      {dialog === "copy" && <CopySubflow subflow={subflow} onClose={() => setDialog(null)} />}
      {dialog === "delete" && (
        <DeleteSubflow subflow={subflow} onClose={() => setDialog(null)} onDeleted={onChanged} />
      )}
    </li>
  );
}
