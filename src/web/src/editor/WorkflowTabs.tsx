import { msg } from "../i18n";
import { useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { Link, useNavigate } from "react-router";
import { type Workflow } from "../api";
import { useApi } from "../where";
import { Icon } from "../icons";
import { FormDialog, Menu } from "../ui";
import { useSavedFate } from "./Saved";

export function WorkflowTabs({ workflow, workflows }: { workflow: Workflow; workflows: Workflow[] }) {
  const active = useRef<HTMLDivElement>(null);
  useEffect(() => {
    active.current?.scrollIntoView({ block: "nearest", inline: "nearest" });
  }, [workflow.id, workflows]);
  const api = useApi();
  const pid = workflow.project_id;
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  // Which workflow a dialog is about: the menu of every tab acts on its own workflow.
  const [dialog, setDialog] = useState<{ kind: "new" | "edit" | "copy" | "delete"; target: Workflow } | null>(
    null,
  );
  const refresh = () => queryClient.invalidateQueries({ queryKey: ["workflows", pid] });
  const open = async (w: Workflow) => {
    await refresh();
    navigate(`/projects/${pid}/${w.id}`);
  };

  const target = dialog?.target ?? workflow;
  const naming = {
    new: { title: msg.workflowTabs.newWorkflow, submit: msg.workflowTabs.createWorkflow, value: msg.workflowTabs.workflow(workflows.length + 1), about: "" },
    edit: { title: msg.workflowTabs.editWorkflow, submit: msg.workflowTabs.save, value: target.name, about: target.description ?? "" },
    copy: { title: msg.workflowTabs.copyWorkflow, submit: msg.workflowTabs.createCopy, value: msg.workflowTabs.copy(target.name), about: target.description ?? "" },
  };

  return (
    <nav className="workflow-tabs" aria-label={msg.workflowTabs.workflows}>
      <select aria-label={msg.workflowTabs.allWorkflows} value="" onChange={(e) => navigate(`/projects/${pid}/${e.target.value}`)}>
        <option value="" disabled>{msg.workflowTabs.all}</option>
        {workflows.map((w) => <option key={w.id} value={w.id} dir="auto">{w.name}</option>)}
      </select>
      <div className="workflow-strip">
        {workflows.map((w) => (
          <div key={w.id} ref={w.id === workflow.id ? active : undefined} className="workflow-tab" aria-current={w.id === workflow.id ? "page" : undefined}>
            <Link
              to={`/projects/${pid}/${w.id}`}
              aria-current={w.id === workflow.id ? "page" : undefined}
              title={w.description || undefined}
              dir="auto"
            >
              {w.name}
            </Link>
            <Menu
              label={msg.workflowTabs.actionsFor(w.name)}
              items={[
                { label: msg.workflowTabs.editNameAndDescription, icon: "pencil", run: () => setDialog({ kind: "edit", target: w }) },
                { label: msg.workflowTabs.makeACopy, icon: "copy", run: () => setDialog({ kind: "copy", target: w }) },
                {
                  label: msg.workflowTabs.deleteText,
                  icon: "trash",
                  danger: true,
                  disabled: workflows.length < 2, // a project keeps at least one
                  run: () => setDialog({ kind: "delete", target: w }),
                },
              ]}
            />
          </div>
        ))}
      </div>
      <button
        className="icon-button new-workflow"
        aria-label={msg.workflowTabs.newWorkflow}
        title={msg.workflowTabs.newWorkflow}
        onClick={() => setDialog({ kind: "new", target: workflow })}
      >
        <Icon name="plus" />
      </button>
      {dialog && dialog.kind !== "delete" && (
        <FormDialog
          title={naming[dialog.kind].title}
          submit={naming[dialog.kind].submit}
          onClose={() => setDialog(null)}
          onSubmit={async ({ name: typed = "", description: about = "" }) => {
            const name = typed.trim();
            const description = about.trim();
            if (dialog.kind === "new") await open(await api.createWorkflow(pid, name, description));
            else if (dialog.kind === "copy") await open(await api.cloneWorkflow(pid, target.id, name, description));
            else {
              await api.updateWorkflow(pid, target.id, { name, description });
              await refresh();
            }
          }}
        >
          <label className="field">
            {msg.workflowTabs.name}
            <input
              name="name"
              dir="auto"
              required
              maxLength={255}
              pattern=".*\S.*"
              defaultValue={naming[dialog.kind].value}
              autoFocus
            />
          </label>
          <label className="field">
            {msg.workflowTabs.description} <small>{msg.workflowTabs.optional}</small>
            <textarea name="description" dir="auto" rows={2} defaultValue={naming[dialog.kind].about} />
          </label>
        </FormDialog>
      )}
      {dialog?.kind === "delete" && (
        <DeleteWorkflow
          target={target}
          onClose={() => setDialog(null)}
          onDeleted={async () => {
            await queryClient.invalidateQueries({ queryKey: ["saved"] });
            // Leave a workflow that is gone; deleting another one keeps this one open.
            if (target.id === workflow.id) await open(workflows.find((w) => w.id !== target.id)!);
            else await refresh();
          }}
        />
      )}
    </nav>
  );
}

function DeleteWorkflow(props: { target: Workflow; onClose: () => void; onDeleted: () => Promise<unknown> }) {
  const api = useApi();
  const { target } = props;
  const saved = useSavedFate(target.project_id, target.id);
  return (
    <FormDialog
      title={msg.workflowTabs.deleteText2(target.name)}
      submit={msg.workflowTabs.deleteWorkflow}
      danger
      onClose={props.onClose}
      onSubmit={async (values) => {
        await api.deleteWorkflow(target.project_id, target.id, await saved.keep(values));
        await props.onDeleted();
      }}
    >
      <p>{msg.workflowTabs.itsNodesResultsAnd}</p>
      {saved.fields}
    </FormDialog>
  );
}
