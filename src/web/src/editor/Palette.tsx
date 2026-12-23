import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useRef, useState } from "react";
import { useAccount } from "../App";
import { api, ApiError, type Component, type DataFile } from "../api";
import { familyGroups, familyName, mainOutput, portLabel } from "../graph";
import { errorText, FormDialog, Menu, useToast } from "../ui";
import { dragged, type NewNode } from "./dnd";
import { SavedTab } from "./Saved";

const SECTIONS = new Map([
  ["subflow", "Inputs and outputs"],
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

const sizeText = (bytes: number) =>
  bytes < 1024 * 1024
    ? `${Math.max(1, Math.round(bytes / 1024))} KB`
    : `${(bytes / 1024 / 1024).toFixed(1)} MB`;

const TABS = { nodes: "Nodes", files: "Data", saved: "Saved" };

export function Palette(props: {
  pid: string;
  wid: string;
  isSubflow: boolean;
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
      {tab === "nodes" && (
        <Nodes
          components={props.isSubflow ? props.components : props.components.filter((c) => c.category_name !== "subflow")}
          onAdd={props.onAdd}
        />
      )}
      {tab === "files" && <Files pid={props.pid} onAdd={props.onAdd} />}
      {tab === "saved" && <SavedTab pid={props.pid} wid={props.wid} isSubflow={props.isSubflow} onAdd={props.onAdd} />}
    </aside>
  );
}

function Nodes({ components, onAdd }: { components: Component[]; onAdd: (item: NewNode) => void }) {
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
    </div>
  );
}

function Files({ pid, onAdd }: { pid: string; onAdd: (item: NewNode) => void }) {
  const { canUpload } = useAccount();
  const files = useQuery({ queryKey: ["files", pid], queryFn: () => api.files(pid), enabled: canUpload });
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

  if (!canUpload) {
    return (
      <div className="palette-body">
        <p className="hint">This server keeps no data files. Add yours in AI-NO on your computer.</p>
      </div>
    );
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
