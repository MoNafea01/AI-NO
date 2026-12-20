import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useRef, useState } from "react";
import { Link, useNavigate } from "react-router";
import { useAccount } from "./App";
import { api, type ApiNode, type Project } from "./api";
import { createExample } from "./example";
import { connections } from "./graph";
import { errorText, FormDialog, Mark, Menu, timeAgo, useToast } from "./ui";

export function Projects() {
  const projects = useQuery({ queryKey: ["projects"], queryFn: api.projects });
  const queryClient = useQueryClient();
  const navigate = useNavigate();
  const toast = useToast();
  const { signOut } = useAccount();
  const fileInput = useRef<HTMLInputElement>(null);
  const [creating, setCreating] = useState(false);
  const [busy, setBusy] = useState(false);
  const refresh = () => queryClient.invalidateQueries({ queryKey: ["projects"] });

  async function openExample() {
    setBusy(true);
    try {
      const { pid, wid } = await createExample();
      void refresh();
      navigate(`/projects/${pid}/${wid}`);
    } catch (e) {
      toast(errorText(e), { tone: "bad" });
      setBusy(false);
    }
  }

  async function importFile(file: File) {
    try {
      let data: unknown;
      try {
        data = JSON.parse(await file.text());
      } catch {
        throw new Error(`${file.name} is not a project exported from AI-NO`);
      }
      const { project_id } = await api.importProject(data, file.name.replace(/(_export)?\.json$/i, ""));
      void refresh();
      navigate(`/projects/${project_id}`);
    } catch (e) {
      toast(errorText(e), { tone: "bad" });
    }
  }

  const list = [...(projects.data ?? [])].sort((a, b) =>
    b.id.localeCompare(a.id),
  );

  return (
    <div className="projects">
      <header>
        <span className="brand">
          <Mark /> AI-NO
        </span>
        {signOut && (
          <button className="button quiet" onClick={signOut}>
            Sign out
          </button>
        )}
      </header>
      <main>
        <div className="projects-head">
          <h1>Projects</h1>
          <button className="button quiet" onClick={() => fileInput.current?.click()}>
            Import
          </button>
          <button className="button primary" onClick={() => setCreating(true)}>
            New project
          </button>
          <input
            ref={fileInput}
            type="file"
            accept=".json"
            hidden
            onChange={(e) => {
              const file = e.target.files?.[0];
              if (file) void importFile(file);
              e.target.value = "";
            }}
          />
        </div>

        {projects.error && (
          <p className="error" role="alert">
            {errorText(projects.error)}{" "}
            <button className="link" onClick={() => projects.refetch()}>
              Try again
            </button>
          </p>
        )}
        {projects.data && !list.length && (
          <section className="first-project">
            <h2>Start with something that works</h2>
            <p>
              The example loads the iris flower data, trains a classifier and measures its accuracy.
              Run it, then change anything you like.
            </p>
            <button className="button primary" disabled={busy} onClick={openExample}>
              Open the example
            </button>
          </section>
        )}
        <ul className="project-grid">
          {list.map((p) => (
            <ProjectCard key={p.id} project={p} onChanged={refresh} />
          ))}
        </ul>
        {list.length > 0 && (
          <button className="link" disabled={busy} onClick={openExample}>
            Add the iris example
          </button>
        )}
      </main>

      {creating && (
        <FormDialog
          title="New project"
          submit="Create project"
          onClose={() => setCreating(false)}
          onSubmit={async ({ name = "", description }) => {
            const project = await api.createProject(name.trim(), description);
            void refresh();
            navigate(`/projects/${project.id}`);
          }}
        >
          <ProjectFields />
        </FormDialog>
      )}
    </div>
  );
}

function ProjectFields({ project }: { project?: Project }) {
  return (
    <>
      <label className="field">
        Name
        <input name="name" dir="auto" required maxLength={255} pattern=".*\S.*" defaultValue={project?.name} autoFocus />
      </label>
      <label className="field">
        Description <small>Optional</small>
        <textarea name="description" dir="auto" rows={2} defaultValue={project?.description ?? ""} />
      </label>
    </>
  );
}

function ProjectCard({ project, onChanged }: { project: Project; onChanged: () => void }) {
  const [dialog, setDialog] = useState<"edit" | "delete" | null>(null);
  const toast = useToast();
  const nodes = useQuery({
    queryKey: ["project-nodes", project.id],
    queryFn: () => api.projectNodes(project.id),
  });

  async function download() {
    try {
      const url = URL.createObjectURL(await api.exportProject(project.id));
      Object.assign(document.createElement("a"), { href: url, download: `${project.name}.json` }).click();
      URL.revokeObjectURL(url);
    } catch (e) {
      toast(errorText(e), { tone: "bad" });
    }
  }

  return (
    <li className="project-card">
      <Link to={`/projects/${project.id}`}>
        <Schematic nodes={nodes.data ?? []} />
        <strong dir="auto">{project.name}</strong>
        {project.description && <p dir="auto">{project.description}</p>}
        <small>
          {nodes.data ? `${nodes.data.length} ${nodes.data.length === 1 ? "node" : "nodes"}, ` : ""}
          created {timeAgo(project.created_at)}
        </small>
      </Link>
      <Menu
        label={`Actions for ${project.name}`}
        items={[
          { label: "Rename", run: () => setDialog("edit") },
          { label: "Export", run: () => void download() },
          { label: "Delete", run: () => setDialog("delete"), danger: true },
        ]}
      />
      {dialog === "edit" && (
        <FormDialog
          title="Rename project"
          submit="Save"
          onClose={() => setDialog(null)}
          onSubmit={async ({ name = "", description }) => {
            await api.updateProject(project.id, { name: name.trim(), description });
            onChanged();
          }}
        >
          <ProjectFields project={project} />
        </FormDialog>
      )}
      {dialog === "delete" && (
        <FormDialog
          title={`Delete ${project.name}?`}
          submit="Delete project"
          danger
          onClose={() => setDialog(null)}
          onSubmit={async () => {
            await api.deleteProject(project.id);
            onChanged();
          }}
        >
          <p>Its workflows, results and uploaded files are deleted too. This can't be undone.</p>
        </FormDialog>
      )}
    </li>
  );
}

/** The project's own graph in miniature: easier to recognise than a name. */
function Schematic({ nodes }: { nodes: ApiNode[] }) {
  const first = nodes[0]?.workflow_id;
  const shown = nodes.filter((n) => n.workflow_id === first);
  const at = new Map(
    shown.map((n) => [n.id, [n.gui_meta?.location_x ?? 0, n.gui_meta?.location_y ?? 0] as const]),
  );
  const xs = [...at.values()].map((p) => p[0]);
  const ys = [...at.values()].map((p) => p[1]);
  const [x0, y0] = [Math.min(0, ...xs), Math.min(0, ...ys)];
  const width = Math.max(600, Math.max(...xs, 0) - x0 + 200);
  const height = Math.max(260, Math.max(...ys, 0) - y0 + 110);
  return (
    <svg className="schematic" viewBox={`${x0 - 40} ${y0 - 40} ${width + 80} ${height + 80}`} aria-hidden="true">
      {connections(shown).map((c) => {
        const [sx, sy] = at.get(c.source)!;
        const [tx, ty] = at.get(c.target)!;
        const [a, b] = [sx + 200, sy + 55];
        const bend = Math.max(60, Math.abs(tx - a) / 2);
        return (
          <path
            key={c.target + c.input}
            d={`M${a} ${b}C${a + bend} ${b} ${tx - bend} ${ty + 55} ${tx} ${ty + 55}`}
          />
        );
      })}
      {shown.map((n) => {
        const [x, y] = at.get(n.id)!;
        return <rect key={n.id} className={n.status} x={x} y={y} width="200" height="110" rx="16" />;
      })}
    </svg>
  );
}
