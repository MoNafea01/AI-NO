import { msg } from "./i18n";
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



export function Subflows() {
  const subflows = useQuery({ queryKey: ["subflows"], queryFn: api.subflows });
  const queryClient = useQueryClient();
  const navigate = useNavigate();
  const [creating, setCreating] = useState(false);
  const refresh = () => void queryClient.invalidateQueries({ queryKey: ["subflows"] });

  return (
    <ListPage
      title={msg.subflows.subflows}
      actions={
        <button className="button primary" onClick={() => setCreating(true)}>
          <Icon name="plus" />
          {msg.subflows.newSubflow}
        </button>
      }
    >
      {subflows.isPending && <p role="status">{msg.subflows.loadingSubflows}</p>}
      {subflows.error && (
        <p className="error" role="alert">
          {errorText(subflows.error)}{" "}
          <button className="link" onClick={() => subflows.refetch()}>
            {msg.subflows.tryAgain}
          </button>
        </p>
      )}
      {subflows.data && !subflows.data.length && (
        <section className="first-project">
          <h2>{msg.subflows.keepStepsYouRepeat}</h2>
          <p>
            {msg.subflows.aSubflowIsA}
          </p>
          <button className="button primary" onClick={() => setCreating(true)}>
            {msg.subflows.makeASubflow}
          </button>
        </section>
      )}
      <ul className="project-grid">
        {subflows.data?.map((f) => <SubflowCard key={f.id} subflow={f} onChanged={refresh} />)}
      </ul>
      <Elsewhere kind="subflow" />

      {creating && (
        <FormDialog
          title={msg.subflows.newSubflow}
          submit={msg.subflows.createSubflow}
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
  if (uses.isPending) return <span className="used-in" role="status">{msg.subflows.checkingWhereThisSubflow}</span>;
  if (uses.isError) return <span className="used-in" role="alert">{msg.subflows.couldNotCheckWhere} <button type="button" className="link" onClick={() => void uses.refetch()}>{msg.subflows.tryAgain}</button></span>;
  if (!uses.data?.length) return <span className="used-in">{msg.subflows.itIsNotUsed}</span>;
  const places = [...new Set(uses.data.map((u) => `${u.project} / ${u.workflow}`))];
  return (
    <span className="used-in">
      {msg.subflows.itIsUsedIn} <span dir="auto">{places.join(", ")}</span>{msg.subflows.itsNodesStayThere}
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
      what={msg.subflows.subflow}
      onClose={props.onClose}
      onDeleted={() => {
        props.onDeleted();
        refreshWorkflows(queryClient);
      }}
    >
      {msg.subflows.itsVersionsResultsAnd}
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
            ? msg.subflows.version(version.number, msg.amount.input(version.inputs.length), msg.amount.output(version.outputs.length))
            : msg.subflows.notPublishedYet}
        </small>
      </Link>
      <Menu
        label={msg.subflows.actionsFor(subflow.name)}
        items={[
          { label: msg.subflows.rename, icon: "pencil", run: () => setDialog("edit") },
          { label: msg.subflows.makeACopy, icon: "copy", run: () => setDialog("copy") },
          ...sync.items,
          { label: msg.subflows.deleteText, icon: "trash", run: () => setDialog("delete"), danger: true },
        ]}
      />
      <SyncMark project={subflow} />
      {sync.dialog}
      {dialog === "edit" && (
        <FormDialog
          title={msg.subflows.renameSubflow}
          submit={msg.subflows.save}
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
