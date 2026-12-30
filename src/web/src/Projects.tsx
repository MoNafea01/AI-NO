import { useQuery, useQueryClient } from "@tanstack/react-query";
import { type ReactNode, useRef, useState } from "react";
import { Link, NavLink, useNavigate, useSearchParams } from "react-router";
import { HeaderEnd } from "./Header";
import { Icon, type IconName } from "./icons";
import { Intro } from "./IntroBand";
import { useIntroHidden } from "./intro";
import { useAccount } from "./App";
import { api, type ApiNode, type Direction, type Project } from "./api";
import { createExample, EXAMPLES, type ExampleName } from "./examples";
import { cables, directionOf, isVertical, slanted } from "./graph";
import { useAppearance } from "./appearance";
import { useSavedFate } from "./editor/Saved";
import { Elsewhere, SyncMark, useSyncItem, useSyncOf } from "./Sync";
import { errorText, FormDialog, Mark, Menu, saveBlob, timeAgo, useToast } from "./ui";
import { useApi } from "./where";
import "./projects-layout.css";

const VIEWS = {
  cards: ["Cards", "grid"],
  list: ["List", "list"],
} as const satisfies Record<string, readonly [string, IconName]>;
type View = keyof typeof VIEWS;
const VIEW_KEY = "aino.view";

export const defaultView = (narrow: boolean): View => narrow ? "list" : "cards";
export const datasetLabel = (name: string) => name === "iris" ? "Iris flowers" : name === "fashion_mnist" ? "Fashion-MNIST" : name;

/** Cards or a list, as last chosen in this browser. */
function useView() {
  const [view, setView] = useState<View>(() => {
    try {
      const saved = localStorage.getItem(VIEW_KEY);
      return saved === "list" || saved === "cards" ? saved : defaultView(window.matchMedia("(max-width: 640px)").matches);
    } catch {
      return "cards"; // storage is blocked
    }
  });
  const choose = (next: View) => {
    setView(next);
    try {
      localStorage.setItem(VIEW_KEY, next);
    } catch {
      // It lasts as long as the page.
    }
  };
  return [view, choose] as const;
}

/** The page around the lists of projects, subflows and inference flows. */
export function Home({ actions, children, intro, showViews = true }: {
  actions: ReactNode;
  children: ReactNode;
  /** Shown above the lists. */
  intro?: ReactNode;
  showViews?: boolean;
}) {
  const { canServe } = useAccount();
  const [view, setView] = useView();
  return (
    <div className="projects">
      <header>
        <span className="brand">
          <Mark /> AI-NO
        </span>
        <HeaderEnd />
      </header>
      <main className={view}>
        {intro}
        <div className="projects-head">
          <nav aria-label="Your work">
            <NavLink to="/" end>
              <Icon name="projects" />
              Projects
            </NavLink>
            <NavLink to="/subflows">
              <Icon name="subflows" />
              Subflows
            </NavLink>
            {canServe && (
              <NavLink to="/inference">
                <Icon name="inference" />
                Inference
              </NavLink>
            )}
          </nav>
          {showViews && <div className="views" role="group" aria-label="Show as">
            {(Object.keys(VIEWS) as View[]).map((v) => (
              <button key={v} className="icon-button" aria-pressed={view === v} aria-label={VIEWS[v][0]} title={VIEWS[v][0]} onClick={() => setView(v)}>
                <Icon name={VIEWS[v][1]} />
              </button>
            ))}
          </div>
          }
          <div className="project-actions">{actions}</div>
        </div>
        {children}
      </main>
    </div>
  );
}

export function Projects() {
  const projects = useQuery({ queryKey: ["projects"], queryFn: api.projects });
  const queryClient = useQueryClient();
  const navigate = useNavigate();
  const [importError, setImportError] = useState("");
  const [filtersOpen, setFiltersOpen] = useState(false);
  const [choosing, setChoosing] = useState(false);
  const fileInput = useRef<HTMLInputElement>(null);
  const [creating, setCreating] = useState(false);
  const introHidden = useIntroHidden();
  const refresh = () => queryClient.invalidateQueries({ queryKey: ["projects"] });

  async function importFile(file: File) {
    setImportError("");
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
      setImportError(errorText(e));
    }
  }

  const list = [...(projects.data ?? [])].sort((a, b) =>
    b.id.localeCompare(a.id),
  );
  // In the address, so that coming back from a project keeps them.
  const [search, setSearch] = useSearchParams();
  const filters = (["models", "datasets"] as const).map((kind) => {
    const all = [...new Set(list.flatMap((p) => p[kind]))].sort((a, b) => a.localeCompare(b));
    const asked = search.get(kind) ?? "";
    return { kind, all, value: all.includes(asked) ? asked : "" }; // what no project uses any more is no filter
  });
  const filtering = filters.some((f) => f.value);
  const shown = list.filter((p) => filters.every((f) => !f.value || p[f.kind].includes(f.value)));
  const setFilter = (kind: string, value: string) =>
    setSearch(
      (now) => {
        if (value) now.set(kind, value);
        else now.delete(kind);
        return now;
      },
      { replace: true },
    );

  return (
    <Home
      showViews={!projects.data || list.length > 0}
      intro={!introHidden && <Intro onExample={() => setChoosing(true)} />}
      actions={
        <>
          {(!projects.data || list.length > 0) && <button className="button quiet" onClick={() => setChoosing(true)}>
            <Icon name="book" />
            Examples
          </button>}
          <button className="button quiet" onClick={() => fileInput.current?.click()}>
            <Icon name="upload" />
            Import
          </button>
          <button className="button primary" onClick={() => setCreating(true)}>
            <Icon name="plus" />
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
        </>
      }
    >
        {importError && <p className="error" role="alert">{importError} <button className="link" onClick={() => setImportError("")}>Dismiss</button></p>}
        {projects.isPending && <p role="status">Loading projects...</p>}
        {projects.error && (
          <p className="error" role="alert">
            {errorText(projects.error)}{" "}
            <button className="link" onClick={() => projects.refetch()}>
              Try again
            </button>
          </p>
        )}
        {introHidden && projects.data && !list.length && (
          <section className="first-project">
            <h2>Start with something that works</h2>
            <p>Open a finished example, then change anything you like.</p>
            <button className="button primary" onClick={() => setChoosing(true)}>
              <Icon name="book" />
              Choose an example
            </button>
          </section>
        )}
        {list.length > 1 && filters.some((f) => f.all.length) && (
          <div className="project-filter-area">
          <button className="button quiet project-filter-toggle" aria-expanded={filtersOpen} onClick={() => setFiltersOpen(!filtersOpen)}>Filters{filtering ? ` (${filters.filter((f) => f.value).length})` : ""}</button>
          <div className={`project-filters${filtersOpen ? " open" : ""}`} role="group" aria-label="Filter projects">
            {filters.map(({ kind, all, value }) =>
              all.length ? (
                <select
                  key={kind}
                  aria-label={kind === "models" ? "Model" : "Dataset"}
                  value={value}
                  onChange={(e) => setFilter(kind, e.target.value)}
                >
                  <option value="">{kind === "models" ? "All models" : "All datasets"}</option>
                  {all.map((name) => (
                    <option key={name} value={name}>{kind === "datasets" ? datasetLabel(name) : name}</option>
                  ))}
                </select>
              ) : null,
            )}
            {filtering && (
              <>
                <span role="status">
                  {shown.length} of {list.length} projects
                </span>
                <button className="link" onClick={() => setSearch({}, { replace: true })}>
                  Clear filters
                </button>
              </>
            )}
          </div>
          </div>
        )}
        {filtering && !shown.length && <p className="hint">No project uses both.</p>}
        <ul className="project-grid">
          {shown.map((p) => (
            <ProjectCard key={p.id} project={p} onChanged={refresh} />
          ))}
        </ul>
        <Elsewhere kind="project" />
      {choosing && (
        <ChooseExample
          onClose={() => setChoosing(false)}
          onMade={(id) => {
            void refresh();
            navigate(`/projects/${id}`);
          }}
        />
      )}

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
    </Home>
  );
}

function ChooseExample(props: { onClose: () => void; onMade: (id: string) => void }) {
  const { canUpload } = useAccount();
  const queryClient = useQueryClient();
  const [chosen, setChosen] = useState<ExampleName>("iris");
  const [file, setFile] = useState<File | null>(null);
  return (
    <FormDialog
      title="Examples"
      submit="Open example"
      onClose={props.onClose}
      onSubmit={async () => {
        const components = await queryClient.fetchQuery({ queryKey: ["components"], queryFn: api.components, staleTime: Infinity });
        props.onMade(await createExample(chosen, components, file));
      }}
    >
      <fieldset className="choices">
        <legend>Choose one to open as a new project</legend>
        {EXAMPLES.map(({ name, title, about }) => {
          const away = name === "garbage" && !canUpload;
          return (
            <label key={name}>
              <input type="radio" name="example" checked={chosen === name} disabled={away} onChange={() => setChosen(name)} />
              <span>
                {title}
                <small>{about}</small>
                {away && <small>It needs your images, so open it in AI-NO on your computer.</small>}
              </span>
            </label>
          );
        })}
      </fieldset>
      {chosen === "garbage" && (
        <label className="field">
          Your images
          <input type="file" accept=".zip" required onChange={(e) => setFile(e.target.files?.[0] ?? null)} />
          <small>A zip file with one folder of images for each class, such as paper, shoes and battery.</small>
        </label>
      )}
    </FormDialog>
  );
}

export function ProjectFields({ project }: { project?: { name: string; description: string | null } }) {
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
  const sync = useSyncItem(project, "project");
  const nodes = useQuery({
    queryKey: ["project-nodes", project.id],
    queryFn: () => api.projectNodes(project.id),
  });
  const count = nodes.data?.filter((n) => !n.parent_id).length;

  async function download() {
    try {
      saveBlob(await api.exportProject(project.id), `${project.name}.json`);
    } catch (e) {
      toast(errorText(e), { tone: "bad" });
    }
  }

  return (
    <li className="project-card">
      <Link to={`/projects/${project.id}`}>
        <Schematic nodes={nodes.data ?? []} />
        <strong dir="auto" title={project.name}>{project.name}</strong>
        {project.description && <p dir="auto">{project.description}</p>}
        <small>
          {nodes.data?.some((n) => n.status === "failed") && "Failed node - "}
          {count === undefined ? "" : `${count} ${count === 1 ? "node" : "nodes"}, `}
          created {timeAgo(project.created_at)}
        </small>
      </Link>
      <Menu
        label={`Actions for ${project.name}`}
        items={[
          { label: "Rename", icon: "pencil", run: () => setDialog("edit") },
          { label: "Export", icon: "download", run: () => void download() },
          ...sync.items,
          { label: "Delete", icon: "trash", run: () => setDialog("delete"), danger: true },
        ]}
      />
      <SyncMark project={project} />
      {sync.dialog}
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
        <DeleteProject project={project} what="project" onClose={() => setDialog(null)} onDeleted={onChanged}>
          Its workflows, results and uploaded files are deleted too. This can't be undone.
        </DeleteProject>
      )}
    </li>
  );
}

export function DeleteProject(props: {
  project: { id: string; name: string };
  what: "project" | "subflow" | "inference flow";
  onClose: () => void;
  onDeleted: () => void;
  children: ReactNode;
}) {
  const api = useApi();
  const { project } = props;
  const queryClient = useQueryClient();
  const { isLocal } = useAccount();
  const synced = useSyncOf(project.id);
  const saved = useSavedFate(project.id, undefined, props.what === "subflow");
  return (
    <FormDialog
      title={`Delete ${project.name}?`}
      submit={`Delete ${props.what}`}
      danger
      onClose={props.onClose}
      onSubmit={async (values) => {
        const keep = await saved.keep(values);
        // Told first, or the deletion would be sent to the server.
        const onlyHere = values.where === "here";
        if (onlyHere) await api.switchSync(project.id, false);
        try {
          await api.deleteProject(project.id, keep);
        } catch (e) {
          if (onlyHere) await api.switchSync(project.id, true).catch(() => {});
          throw e;
        }
        props.onDeleted();
        void queryClient.invalidateQueries({ queryKey: ["sync"] });
      }}
    >
      <p>{props.children}</p>
      {synced && !synced.needed && (
        <fieldset className="choices">
          <legend>Delete it from</legend>
          <label>
            <input type="radio" name="where" value="here" defaultChecked />
            This computer only. It stays on the server
          </label>
          <label>
            <input type="radio" name="where" value="everywhere" />
            Everywhere: the server and all your computers
          </label>
        </fieldset>
      )}
      {synced?.needed && (
        <p>It is synced, because a synced project uses it. So it is deleted from the server and all your computers.</p>
      )}
      {!isLocal && props.what !== "inference flow" && <p>If it is synced to a computer of yours, it is deleted there too.</p>}
      {saved.fields}
    </FormDialog>
  );
}

const OPPOSITE = { right: "left", left: "right", down: "up", up: "down" } as const;

/** The middle of one side of a node in the miniature. */
const edgeOf = ([x, y]: readonly [number, number], side: Direction) =>
  (({ right: [x + 200, y + 55], left: [x, y + 55], down: [x + 100, y + 110], up: [x + 100, y] }) as const)[side];

/** A point moved away from the side it is on: the handle of a curve. */
const pulled = ([x, y]: readonly [number, number], side: Direction, by: number) =>
  (({ right: [x + by, y], left: [x - by, y], down: [x, y + by], up: [x, y - by] }) as const)[side];

/** The project's own graph in miniature: easier to recognise than a name. */
export function Schematic({ nodes }: { nodes: ApiNode[] }) {
  const { theme } = useAppearance();
  const first = nodes[0]?.workflow_id;
  const workflow = nodes.filter((n) => n.workflow_id === first);
  const shown = workflow.filter((n) => !n.parent_id);
  const at = new Map(
    shown.map((n) => [n.id, [n.gui_meta?.location_x ?? 0, n.gui_meta?.location_y ?? 0] as const]),
  );
  const facing = new Map(shown.map((n) => [n.id, directionOf(n)]));
  const xs = [...at.values()].map((p) => p[0]);
  const ys = [...at.values()].map((p) => p[1]);
  const [x0, y0] = [Math.min(0, ...xs), Math.min(0, ...ys)];
  const width = Math.max(600, Math.max(...xs, 0) - x0 + 200);
  const height = Math.max(260, Math.max(...ys, 0) - y0 + 110);
  return (
    <svg className="schematic" viewBox={`${x0 - 40} ${y0 - 40} ${width + 80} ${height + 80}`} aria-hidden="true">
      {cables(workflow).map((c) => {
        const from = facing.get(c.source)!;
        const to = facing.get(c.target)!;
        const [ax, ay] = edgeOf(at.get(c.source)!, from);
        const [bx, by] = edgeOf(at.get(c.target)!, OPPOSITE[to]);
        if (theme === "bench" || theme === "atelier") {
          const bend = Math.max(60, (Math.abs(bx - ax) + Math.abs(by - ay)) / 3);
          const [cx, cy] = pulled([ax, ay], from, bend);
          const [dx, dy] = pulled([bx, by], OPPOSITE[to], bend);
          return <path key={c.target + c.input} d={`M${ax} ${ay}C${cx} ${cy} ${dx} ${dy} ${bx} ${by}`} />;
        }
        const [mx, my] = [(ax + bx) / 2, (ay + by) / 2];
        let corners: [number, number][] = [[bx, ay]];
        if (isVertical(from) && isVertical(to)) corners = [[ax, my], [bx, my]];
        else if (isVertical(from)) corners = [[ax, by]];
        else if (!isVertical(to)) corners = [[mx, ay], [mx, by]];
        const points = [[ax, ay], ...corners, [bx, by]] as [number, number][];
        return <path key={c.target + c.input} d={theme === "metro" ? slanted(points) : `M${points.join("L")}`} />;
      })}
      {shown.map((n) => {
        const [x, y] = at.get(n.id)!;
        return <rect key={n.id} className={n.status} x={x} y={y} width="200" height="110" />;
      })}
    </svg>
  );
}
