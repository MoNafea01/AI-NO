import { componentName, componentText } from "../i18n/nodes";
import { msg } from "../i18n";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { type DragEvent, useRef, useState } from "react";
import { useAccount } from "../App";
import { ApiError, type Component, type Project } from "../api";
import { useApi } from "../where";
import { familyGroups, familyName, mainOutput, portLabel } from "../graph";
import { Icon } from "../icons";
import { errorText, FormDialog, Menu, sizeText, Tabs, useToast } from "../ui";
import { DRAG_TYPE, dragged, type NewNode } from "./dnd";
import { TrainedTab } from "./InferenceNodes";
import { RemoveDialog } from "./Remove";
import { SavedTab } from "./Saved";

const SECTIONS = () => new Map([
  ["subflow", msg.palette.inputsAndOutputs],
  ["inference", msg.palette.requestAndResponse],
  ["inputs", msg.palette.loadData],
  ["preprocessors", msg.palette.prepareData],
  ["core", msg.palette.trainAndMeasure],
  ["models", msg.palette.models],
  ["networks", msg.palette.neuralNetworks],
  ["custom", msg.palette.splitAndJoin],
  ["outputs", msg.palette.save],
]);
/** Long sections start closed. */
const CLOSED = ["models", "networks", "preprocessors"];


const TABS = { get nodes() { return msg.palette.nodes; }, get files() { return msg.palette.data; }, get saved() { return msg.palette.saved; }, get trained() { return msg.palette.trained; } } as const;
const TAB_ICONS = { nodes: "blocks", files: "data", saved: "saved", trained: "trained" } as const;
const TABS_OF: Record<Project["kind"], (keyof typeof TABS)[]> = {
  project: ["nodes", "files", "saved"],
  subflow: ["nodes", "files", "saved"],
  inference: ["nodes", "trained"],
};

/** Whether a project of this kind can have the node. */
const fits = (kind: Project["kind"], c: Component) =>
  kind === "inference" ? c.in_inference : c.category_name !== "inference" && (kind === "subflow" || c.category_name !== "subflow");

export function Palette(props: {
  pid: string;
  wid: string;
  kind: Project["kind"];
  components: Component[];
  onAdd: (item: NewNode) => void;
}) {
  const [tab, setTab] = useState<keyof typeof TABS>("nodes");
  /** Something of the user's that is on its way, to the canvas or the bin. */
  const [moving, setMoving] = useState<NewNode | null>(null);
  const [removing, setRemoving] = useState<NewNode | null>(null);
  return (
    <aside
      className="palette"
      aria-label={msg.palette.addToTheWorkflow}
      onDragStart={(e) => {
        const text = e.dataTransfer.getData(DRAG_TYPE);
        const item: NewNode | null = text ? JSON.parse(text) : null;
        // Later, as Chrome ends a drag if the page changes while it starts.
        if (item && item.kind !== "component") setTimeout(() => setMoving(item));
      }}
      onDragEnd={() => setMoving(null)}
    >
      <Tabs label={msg.palette.addToTheWorkflow} icons={Object.fromEntries(TABS_OF[props.kind].map((t) => [TABS[t], TAB_ICONS[t]]))} items={TABS_OF[props.kind].map((t) => TABS[t])}
        value={TABS[tab]} onChange={(label) => setTab(TABS_OF[props.kind].find((t) => TABS[t] === label)!)}>
      {tab === "nodes" && (
        <Nodes
          components={props.components.filter((c) => fits(props.kind, c))}
          // They are what is used here, not something among others.
          titles={props.kind === "inference" ? { core: msg.palette.useWhatWasTrained, networks: msg.palette.neuralNetworks } : {}}
          onAdd={props.onAdd}
        />
      )}
      {tab === "files" && <Files pid={props.pid} onAdd={props.onAdd} onRemove={setRemoving} />}
      {tab === "saved" && (
        <SavedTab pid={props.pid} wid={props.wid} isSubflow={props.kind === "subflow"} onAdd={props.onAdd} onRemove={setRemoving} />
      )}
      {tab === "trained" && <TrainedTab pid={props.pid} onAdd={props.onAdd} onRemove={setRemoving} />}
      </Tabs>
      {moving && (
        <Bin
          onDrop={() => {
            setRemoving(moving);
            setMoving(null);
          }}
        />
      )}
      {removing && <RemoveDialog item={removing} pid={props.pid} wid={props.wid} onClose={() => setRemoving(null)} />}
    </aside>
  );
}

/** Only there while something is dragged. The menus have Delete too, for the keyboard and for touch. */
function Bin({ onDrop }: { onDrop: () => void }) {
  const [over, setOver] = useState(false);
  const enter = (e: DragEvent) => {
    e.preventDefault();
    e.dataTransfer.dropEffect = "move";
    setOver(true);
  };
  return (
    <div
      className={`bin${over ? " over" : ""}`}
      onDragEnter={enter}
      onDragOver={enter}
      onDragLeave={() => setOver(false)}
      onDrop={(e) => {
        e.preventDefault();
        onDrop();
      }}
    >
      <svg viewBox="0 0 16 16" aria-hidden="true">
        <path d="M2.5 4.5h11M6 4.5V3h4v1.5M4 4.5l.6 8.5h6.8l.6-8.5M6.7 7v3.5M9.3 7v3.5" />
      </svg>
      {msg.palette.dropHereToDelete}
    </div>
  );
}

function Nodes({ components, titles, onAdd }: {
  components: Component[];
  titles: Record<string, string>;
  onAdd: (item: NewNode) => void;
}) {
  const [search, setSearch] = useState("");
  const words = search.toLowerCase().split(/\s+/).filter(Boolean);
  const found = components
    .filter((c) => {
      const text =
        `${c.displayed_name} ${componentName(c)} ${componentText(c)} ${c.name} ${c.category_name} ${familyName(c.family)} ${c.description}`.toLowerCase();
      return words.every((w) => text.includes(w));
    })
    .sort((a, b) => a.order - b.order);
  const sections = new Set([...SECTIONS().keys(), ...components.map((c) => c.category_name)]);

  return (
    <div className="palette-body">
      <div className="palette-search">
      <svg viewBox="0 0 20 20" aria-hidden="true"><circle cx="8" cy="8" r="5" /><path d="m12 12 4 4" /></svg>
      <input
        type="search"
        placeholder={msg.palette.searchNodes}
        aria-label={msg.palette.searchNodes}
        value={search}
        onChange={(e) => setSearch(e.target.value)}
      />
      </div>
      {!found.length && <p className="hint">{msg.palette.noNodeMatches(search)}</p>}
      {[...sections].map((section) => {
        const items = found.filter((c) => c.category_name === section);
        if (!items.length) return null;
        // Searching opens every section that has a match.
        const searching = words.length > 0;
        return (
          <details key={`${section}${searching}`} open={searching || section in titles || !CLOSED.includes(section)}>
            <summary>
              {titles[section] ?? SECTIONS().get(section) ?? portLabel(section)} <small>{items.length}</small>
            </summary>
            {familyGroups(section, items).map(({ family, items: members }) => {
              const buttons = members.map((c) => (
                <button
                  key={c.name}
                  className={`palette-item ${mainOutput(c)}`}
                  title={componentText(c)}
                  onClick={() => onAdd({ kind: "component", name: c.name })}
                  {...dragged({ kind: "component", name: c.name })}
                >
                  {c.name === "node_loader" ? msg.palette.loadSavedResult : componentName(c)}
                  {c.name === "data_loader" && <small>{msg.palette.builtInDataOr}</small>}
                  {c.name === "node_loader" && <small>{msg.palette.aPreviouslySavedResult}</small>}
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

function Files(props: { pid: string; onAdd: (item: NewNode) => void; onRemove: (item: NewNode) => void }) {
  const api = useApi();
  const { pid, onAdd, onRemove } = props;
  const { canUpload } = useAccount();
  const files = useQuery({ queryKey: ["files", pid], queryFn: () => api.files(pid), enabled: canUpload });
  const queryClient = useQueryClient();
  const toast = useToast();
  const input = useRef<HTMLInputElement>(null);
  const [replacing, setReplacing] = useState<File | null>(null);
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
        <p className="hint">{msg.palette.thisServerKeepsNo}</p>
      </div>
    );
  }
  return (
    <div
      className={`palette-body${over ? " drop-here" : ""}`}
      onDragOver={(e) => {
        if (!e.dataTransfer.types.includes(msg.palette.files)) return;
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
        <Icon name="upload" />
        {busy ? msg.palette.uploading : msg.palette.uploadAFile}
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
        {msg.palette.csvTsvOrExcel}
      </p>
      <p className="hint">{msg.palette.forImagesAZip}</p>
      {files.error && <p className="error">{errorText(files.error)}</p>}
      {files.data?.map((f) => (
        <div className="palette-row" key={f.name}>
          <button
            className="palette-item data"
            title={msg.palette.addToTheWorkflow}
            onClick={() => onAdd({ kind: "file", name: f.name })}
            {...dragged({ kind: "file", name: f.name })}
          >
            <span dir="auto">{f.name}</span> <small>{sizeText(f.size)}</small>
          </button>
          <Menu
            label={msg.palette.actionsFor(f.name)}
            items={[{ label: msg.palette.deleteText, icon: "trash", danger: true, run: () => onRemove({ kind: "file", name: f.name }) }]}
          />
        </div>
      ))}
      {replacing && (
        <FormDialog
          title={msg.palette.replace(replacing.name)}
          submit={msg.palette.replaceFile}
          onClose={() => setReplacing(null)}
          onSubmit={async () => {
            await api.uploadFile(pid, replacing, true);
            await refresh();
          }}
        >
          <p>{msg.palette.thisProjectAlreadyHas}</p>
        </FormDialog>
      )}
    </div>
  );
}
