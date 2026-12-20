import { useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link, useNavigate } from "react-router";
import { api, type Workflow } from "../api";
import { FormDialog, Menu } from "../ui";

export function WorkflowTabs({ workflow, workflows }: { workflow: Workflow; workflows: Workflow[] }) {
  const pid = workflow.project_id;
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const [dialog, setDialog] = useState<"new" | "rename" | "copy" | "delete" | null>(null);
  const refresh = () => queryClient.invalidateQueries({ queryKey: ["workflows", pid] });
  const open = async (w: Workflow) => {
    await refresh();
    navigate(`/projects/${pid}/${w.id}`);
  };

  const naming = {
    new: { title: "New workflow", submit: "Create workflow", value: `Workflow ${workflows.length + 1}` },
    rename: { title: "Rename workflow", submit: "Save", value: workflow.name },
    copy: { title: "Copy workflow", submit: "Create copy", value: `${workflow.name} copy` },
  };

  return (
    <nav className="workflow-tabs" aria-label="Workflows">
      {workflows.map((w) => (
        <Link
          key={w.id}
          to={`/projects/${pid}/${w.id}`}
          aria-current={w.id === workflow.id ? "page" : undefined}
          dir="auto"
        >
          {w.name}
        </Link>
      ))}
      <Menu
        label="Workflow actions"
        items={[
          { label: "New workflow", run: () => setDialog("new") },
          { label: "Rename", run: () => setDialog("rename") },
          { label: "Make a copy", run: () => setDialog("copy") },
          {
            label: "Delete",
            danger: true,
            disabled: workflows.length < 2, // a project keeps at least one
            run: () => setDialog("delete"),
          },
        ]}
      />
      {dialog && dialog !== "delete" && (
        <FormDialog
          title={naming[dialog].title}
          submit={naming[dialog].submit}
          onClose={() => setDialog(null)}
          onSubmit={async ({ name: typed = "" }) => {
            const name = typed.trim();
            if (dialog === "new") await open(await api.createWorkflow(pid, name));
            else if (dialog === "copy") await open(await api.cloneWorkflow(pid, workflow.id, name));
            else {
              await api.renameWorkflow(pid, workflow.id, name);
              await refresh();
            }
          }}
        >
          <label className="field">
            Name
            <input
              name="name"
              dir="auto"
              required
              maxLength={255}
              pattern=".*\S.*"
              defaultValue={naming[dialog].value}
              autoFocus
            />
          </label>
        </FormDialog>
      )}
      {dialog === "delete" && (
        <FormDialog
          title={`Delete ${workflow.name}?`}
          submit="Delete workflow"
          danger
          onClose={() => setDialog(null)}
          onSubmit={async () => {
            await api.deleteWorkflow(pid, workflow.id);
            await open(workflows.find((w) => w.id !== workflow.id)!);
          }}
        >
          <p>Its nodes, results and saved versions are deleted too. This can't be undone.</p>
        </FormDialog>
      )}
    </nav>
  );
}
