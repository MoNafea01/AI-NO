import { useQuery, useQueryClient } from "@tanstack/react-query";
import { type DragEvent, useRef, useState } from "react";
import { api, ApiError, type Component, type DataFile, type Saved, type Template } from "../api";
import { familyGroups, familyName, isFullPath, mainOutput, portLabel } from "../graph";
import { errorText, FormDialog, Menu, saveBlob, timeAgo, useToast } from "../ui";
import { DRAG_TYPE } from "./dnd";

export type NewNode =
  | { kind: "component"; name: string }
  | { kind: "file"; name: string }
  | { kind: "saved"; path: string; name: string; carries: Saved["kind"] }
  | { kind: "template"; id: string };

const SECTIONS = new Map([
  ["inputs", "Load data"],
  ["preprocessors", "Prepare data"],
  ["core", "Train and measure"],
  ["models", "Models"],
  ["networks", "Neural networks"],
  ["custom", "Split and join"],
  ["outputs", "Save"],
]);
/** Long sections start closed. */
const CLOSED = ["models", "networks", "preprocessors"];

const dragged = (item: NewNode) => ({
  draggable: true,
  onDragStart: (event: DragEvent) => {
    event.dataTransfer.setData(DRAG_TYPE, JSON.stringify(item));
    event.dataTransfer.effectAllowed = "copy";
  },
});

const sizeText = (bytes: number) =>
  bytes < 1024 * 1024
    ? `${Math.max(1, Math.round(bytes / 1024))} KB`
    : `${(bytes / 1024 / 1024).toFixed(1)} MB`;

const TABS = { nodes: "Nodes", files: "Data", templates: "Templates" };

export function Palette(props: {
  pid: string;
  components: Component[];
  onAdd: (item: NewNode) => void;
}) {
  const [tab, setTab] = useState<keyof typeof TABS>("nodes");
  return (
    <aside className="palette" aria-label="Add to the workflow">
      <div className="tabs" role="tablist">
        {(Object.keys(TABS) as (keyof typeof TABS)[]).map((t) => (
          <button key={t} role="tab" aria-selected={tab === t} onClick={() => setTab(t)}>
            {TABS[t]}
          </button>
        ))}
      </div>
      {tab === "nodes" && <Nodes pid={props.pid} components={props.components} onAdd={props.onAdd} />}
      {tab === "files" && <Files pid={props.pid} onAdd={props.onAdd} />}
      {tab === "templates" && <Templates onAdd={props.onAdd} />}
    </aside>
  );
}

function Nodes({ pid, components, onAdd }: { pid: string; components: Component[]; onAdd: (item: NewNode) => void }) {
  const [search, setSearch] = useState("");
  const words = search.toLowerCase().split(/\s+/).filter(Boolean);
  const found = components
    .filter((c) => {
      const text =
        `${c.displayed_name} ${c.name} ${c.category_name} ${familyName(c.family)} ${c.description}`.toLowerCase();
      return words.every((w) => text.includes(w));
    })
    .sort((a, b) => a.order - b.order);
  const sections = new Set([...SECTIONS.keys(), ...components.map((c) => c.category_name)]);

  return (
    <div className="palette-body">
      <input
        type="search"
        placeholder="Search nodes"
        aria-label="Search nodes"
        value={search}
        onChange={(e) => setSearch(e.target.value)}
      />
      {!found.length && <p className="hint">No node matches “{search}”.</p>}
      {[...sections].map((section) => {
        const items = found.filter((c) => c.category_name === section);
        if (!items.length) return null;
        // Searching opens every section that has a match.
        const searching = words.length > 0;
        return (
          <details key={`${section}${searching}`} open={searching || !CLOSED.includes(section)}>
            <summary>
              {SECTIONS.get(section) ?? portLabel(section)} <small>{items.length}</small>
            </summary>
            {familyGroups(section, items).map(({ family, items: members }) => {
              const buttons = members.map((c) => (
                <button
                  key={c.name}
                  className={`palette-item ${mainOutput(c)}`}
                  title={c.description}
                  onClick={() => onAdd({ kind: "component", name: c.name })}
                  {...dragged({ kind: "component", name: c.name })}
                >
                  {c.displayed_name}
                </button>
              ));
              if (family === null) return buttons;
              return (
                <details key={`${family}${searching}`} className="palette-family" open={searching}>
                  <summary>
                    {familyName(family)} <small>{members.length}</small>
                  </summary>
                  {buttons}
                </details>
              );
            })}
          </details>
        );
      })}
      <SavedResults pid={pid} kind="model" title="Saved nodes" words={words} onAdd={onAdd} />
    </div>
  );
}

/** What the project's Node Savers kept. Adding one makes a Node Loader that reads it. */
function SavedResults(props: {
  pid: string;
  kind: Saved["kind"];
  title: string;
  words?: string[];
  onAdd: (item: NewNode) => void;
}) {
  const { pid, kind, onAdd } = props;
  const saved = useQuery({ queryKey: ["saved", pid], queryFn: () => api.saved(pid) });
  const queryClient = useQueryClient();
  const toast = useToast();
  const [removing, setRemoving] = useState<Saved | null>(null);
  const items = (saved.data ?? []).filter(
    (s) => s.kind === kind && (props.words ?? []).every((w) => `${s.name} ${s.node_name}`.toLowerCase().includes(w)),
  );
  if (!items.length) return null;

  async function download(item: Saved) {
    try {
      saveBlob(await api.downloadSaved(pid, item.path), `${item.name}.pkl`);
    } catch (e) {
      toast(errorText(e), { tone: "bad" });
    }
  }

  return (
    <details open>
      <summary>
        {props.title} <small>{items.length}</small>
      </summary>
      {items.map((s) => {
        const item: NewNode = { kind: "saved", path: s.path, name: s.name, carries: s.kind };
        return (
          <div className="palette-row" key={s.path}>
            <button className={`palette-item ${kind}`} title={s.path} onClick={() => onAdd(item)} {...dragged(item)}>
              <span dir="auto">{s.name}</span> <small>{timeAgo(s.saved_at)}</small>
            </button>
            <Menu
              label={`Actions for ${s.name}`}
              items={[
                { label: "Download", run: () => void download(s) },
                { label: isFullPath(s.path) ? "Remove from list" : "Delete", danger: true, run: () => setRemoving(s) },
              ]}
            />
          </div>
        );
      })}
      {removing && (
        <FormDialog
          title={isFullPath(removing.path) ? `Remove ${removing.name} from the list?` : `Delete ${removing.name}?`}
          submit={isFullPath(removing.path) ? "Remove from list" : "Delete saved result"}
          danger
          onClose={() => setRemoving(null)}
          onSubmit={async () => {
            await api.forgetSaved(pid, removing.path);
            await queryClient.invalidateQueries({ queryKey: ["saved", pid] });
          }}
        >
          <p>
            {isFullPath(removing.path)
              ? `The file stays at ${removing.path}.`
              : "Node Loaders that use it will fail the next time they run."}
          </p>
        </FormDialog>
      )}
    </details>
  );
}

function Files({ pid, onAdd }: { pid: string; onAdd: (item: NewNode) => void }) {
  const files = useQuery({ queryKey: ["files", pid], queryFn: () => api.files(pid) });
  const queryClient = useQueryClient();
  const toast = useToast();
  const input = useRef<HTMLInputElement>(null);
  const [replacing, setReplacing] = useState<File | null>(null);
  const [deleting, setDeleting] = useState<DataFile | null>(null);
  const [busy, setBusy] = useState(false);
  const [over, setOver] = useState(false);
  const refresh = () => queryClient.invalidateQueries({ queryKey: ["files", pid] });

  async function upload(file: File) {
    setBusy(true);
    try {
      await api.uploadFile(pid, file, false);
      await refresh();
    } catch (e) {
      if (e instanceof ApiError && e.status === 409) setReplacing(file);
      else toast(errorText(e), { tone: "bad" });
    } finally {
      setBusy(false);
    }
  }

  return (
    <div
      className={`palette-body${over ? " drop-here" : ""}`}
      onDragOver={(e) => {
        if (!e.dataTransfer.types.includes("Files")) return;
        e.preventDefault();
        setOver(true);
      }}
      onDragLeave={() => setOver(false)}
      onDrop={(e) => {
        e.preventDefault();
        setOver(false);
        const file = e.dataTransfer.files[0];
        if (file) void upload(file);
      }}
    >
      <button className="button" disabled={busy} onClick={() => input.current?.click()}>
        {busy ? "Uploading…" : "Upload a file"}
      </button>
      <input
        ref={input}
        type="file"
        hidden
        accept=".csv,.tsv,.xlsx,.zip"
        onChange={(e) => {
          const file = e.target.files?.[0];
          if (file) void upload(file);
          e.target.value = "";
        }}
      />
      <p className="hint">
        CSV, TSV or Excel, with column names in the first row. The last column is what the model
        learns to predict.
      </p>
      <p className="hint">For images, a zip file with one folder per class.</p>
      {files.error && <p className="error">{errorText(files.error)}</p>}
      {files.data?.map((f) => (
        <div className="palette-row" key={f.name}>
          <button
            className="palette-item data"
            title="Add to the workflow"
            onClick={() => onAdd({ kind: "file", name: f.name })}
            {...dragged({ kind: "file", name: f.name })}
          >
            <span dir="auto">{f.name}</span> <small>{sizeText(f.size)}</small>
          </button>
          <Menu
            label={`Actions for ${f.name}`}
            items={[{ label: "Delete", danger: true, run: () => setDeleting(f) }]}
          />
        </div>
      ))}
      <SavedResults pid={pid} kind="data" title="Saved data" onAdd={onAdd} />
      {replacing && (
        <FormDialog
          title={`Replace ${replacing.name}?`}
          submit="Replace file"
          onClose={() => setReplacing(null)}
          onSubmit={async () => {
            await api.uploadFile(pid, replacing, true);
            await refresh();
          }}
        >
          <p>This project already has a file with that name. Nodes that use it will read the new one.</p>
        </FormDialog>
      )}
      {deleting && (
        <FormDialog
          title={`Delete ${deleting.name}?`}
          submit="Delete file"
          danger
          onClose={() => setDeleting(null)}
          onSubmit={async () => {
            await api.deleteFile(pid, deleting.name);
            await refresh();
          }}
        >
          <p>Nodes that use it will fail the next time they run.</p>
        </FormDialog>
      )}
    </div>
  );
}

function Templates({ onAdd }: { onAdd: (item: NewNode) => void }) {
  const templates = useQuery({ queryKey: ["templates"], queryFn: api.templates });
  const queryClient = useQueryClient();
  const [deleting, setDeleting] = useState<Template | null>(null);
  return (
    <div className="palette-body">
      {templates.error && <p className="error">{errorText(templates.error)}</p>}
      {templates.data?.length === 0 && (
        <p className="hint">
          A template is a finished node you can reuse in any project, such as a trained model. Run a
          node, select it and choose “Save as template”.
        </p>
      )}
      {templates.data?.map((t) => (
        <div className="palette-row" key={t.id}>
          <button
            className="palette-item model"
            title={t.description}
            onClick={() => onAdd({ kind: "template", id: t.id })}
            {...dragged({ kind: "template", id: t.id })}
          >
            <span dir="auto">{t.name}</span>
          </button>
          <Menu
            label={`Actions for ${t.name}`}
            items={[{ label: "Delete", danger: true, run: () => setDeleting(t) }]}
          />
        </div>
      ))}
      {deleting && (
        <FormDialog
          title={`Delete ${deleting.name}?`}
          submit="Delete template"
          danger
          onClose={() => setDeleting(null)}
          onSubmit={async () => {
            await api.deleteTemplate(deleting.id);
            await queryClient.invalidateQueries({ queryKey: ["templates"] });
          }}
        >
          <p>Workflows that use it will fail the next time they run. This can't be undone.</p>
        </FormDialog>
      )}
    </div>
  );
}
