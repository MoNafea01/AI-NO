import { useQuery } from "@tanstack/react-query";
import { ReactFlowProvider, useReactFlow } from "@xyflow/react";
import { useCallback, useEffect, useMemo, useState } from "react";
import { Link, Navigate, useLocation, useParams, useSearchParams } from "react-router";
import { HeaderEnd } from "../Header";
import { Icon, type IconName } from "../icons";
import { useAccount } from "../App";
import { type Api, api as here, type ApiNode, type Component, isActive, type Project, type Workflow } from "../api";
import { useApi, useFlowPlace } from "../where";
import { cardOf, componentOf, isInferenceEnd, isSubflow as isSubflowCard, isSubflowPort, lookOf, nodeTitle, placeTitle, timeText } from "../graph";
import { TorchNotice } from "../Installation";
import { SettingsDialog } from "../Settings";
import { SyncMark } from "../Sync";
import { errorText, FormDialog } from "../ui";
import "./Editor.css";
import { Canvas } from "./Canvas";
import { History, RUN_WORDS } from "./History";
import { Elapsed } from "./Progress";
import { SubflowInspector } from "./SubflowInspector";
import { Inspector } from "./Inspector";
import { SelectionInspector } from "./SelectionInspector";
import type { NewNode } from "./dnd";
import { Palette } from "./Palette";
import { ProblemsPopup } from "./Problems";
import { SubflowUses } from "./SubflowUses";
import { Publish } from "./Publish";
import { EndpointPage } from "./Endpoint";
import { ExamplesPage } from "./Examples";
import { MonitoringPage } from "./Monitoring";
import { PublishInference } from "./PublishInference";
import { RunPlaceMenu, SendFiles, useRunPlace } from "./RunPlace";
import { useWorkflow, type WorkflowStore } from "./useWorkflow";
import { WorkflowTabs } from "./WorkflowTabs";

/** Where the lists are, and what a flow of each kind is called. */
const PART_ICONS: Record<string, IconName> = { Flow: "blocks", Examples: "sparkle", Endpoint: "inference", Monitoring: "chart" };

const HINT_KEY = "aino.hint.connect";

/** Said once, until the first cable is there. */
function ConnectHint({ connected }: { connected: boolean }) {
  const [done] = useState(() => {
    try {
      return localStorage.getItem(HINT_KEY) === "done";
    } catch {
      return false; // storage is blocked
    }
  });
  useEffect(() => {
    if (!connected) return;
    try {
      localStorage.setItem(HINT_KEY, "done");
    } catch {
      // It is said again next time.
    }
  }, [connected]);
  return done || connected ? null : <p className="connect-hint">Drag a node from the list, then connect ports of the same colour.</p>;
}

const HOMES = {
  project: { name: "Projects", path: "/projects", all: "All projects", mark: "" },
  subflow: { name: "Subflows", path: "/subflows", all: "All subflows", mark: "Subflow" },
  inference: { name: "Inference", path: "/inference", all: "All inference flows", mark: "Inference" },
};

export default function Editor() {
  const api = useApi();
  const { projectId = "", workflowId } = useParams();
  const { pathname } = useLocation();
  const { path: flowPath } = useFlowPlace();
  const project = useQuery({ queryKey: ["project", projectId], queryFn: () => api.project(projectId) });
  const workflows = useQuery({ queryKey: ["workflows", projectId], queryFn: () => openWorkflows(api, projectId) });
  const components = useQuery({ queryKey: ["components"], queryFn: here.components, staleTime: Infinity });
  const error = project.error ?? workflows.error ?? components.error;
  if (error) {
    return (
      <div className="notice">
        <p>{errorText(error)}</p>
        <Link to="/projects">Back to projects</Link>
      </div>
    );
  }
  if (!project.data || !workflows.data || !components.data) return <p className="notice">Opening…</p>;
  const workflow = workflows.data.find((w) => w.id === workflowId) ?? workflows.data[0]!;
  // The others are projects with one workflow, but their address does not say so.
  const { kind } = project.data;
  const home = kind === "inference" ? flowPath : HOMES[kind].path;
  const address = kind === "project" ? `/projects/${projectId}/${workflow.id}` : `${home}/${projectId}`;
  if (pathname !== address) return <Navigate to={address} replace />;

  return (
    <ReactFlowProvider key={workflow.id}>
      <Bench
        project={project.data}
        workflow={workflow}
        workflows={workflows.data}
        catalog={components.data}
      />
    </ReactFlowProvider>
  );
}

const opening = new Map<string, Promise<Workflow[]>>();

/** A project always has a workflow to show. */
function openWorkflows(api: Api, pid: string): Promise<Workflow[]> {
  const open = async () => {
    const all = await api.workflows(pid);
    return all.length ? all : [await api.createWorkflow(pid, "Workflow 1")];
  };
  // Shared, so that two simultaneous requests cannot create two workflows.
  const result = opening.get(pid) ?? open().finally(() => opening.delete(pid));
  opening.set(pid, result);
  return result;
}

function Bench(props: {
  project: Project;
  workflow: Workflow;
  workflows: Workflow[];
  catalog: Component[];
}) {
  const api = useApi();
  const { workflow, catalog, project } = props;
  const isSubflow = project.kind === "subflow";
  const isInference = project.kind === "inference";
  const home = HOMES[project.kind];
  const pid = workflow.project_id;
  const wid = workflow.id;
  const runPlace = useRunPlace(pid);
  const store = useWorkflow(pid, wid, runPlace.place);
  const { add, nodes, running, start } = store;
  const [recovering, setRecovering] = useState(false);
  const { canRun, canServe, isLocal } = useAccount();
  const hasEndpoint = isInference && canServe;
  const { path: flowPath, isHere } = useFlowPlace();
  const onServer = isInference && isLocal && !isHere;
  const [search] = useSearchParams();
  const page = hasEndpoint ? search.get("tab") : null;
  /** One of the pages beside the canvas. */
  const onPage = page === "endpoint" || page === "examples" || page === "monitoring";
  const section = isInference ? (onPage ? page[0]!.toUpperCase() + page.slice(1) : "Flow")
    : isSubflow ? "Subflow" : workflow.name;
  useEffect(() => {
    document.title = [section, project.name, "AI-NO"].join(" – ");
    return () => {
      document.title = "AI-NO";
    };
  }, [section, project.name]);
  const flow = useReactFlow();
  const [reveal, setReveal] = useState<{ id: string } | null>(null);
  const [chosen, setChosen] = useState<string[]>([]);
  // The canvas tells it on every render, so the same selection must stay the same array.
  const choose = useCallback(
    (ids: string[]) => setChosen((now) => (now.join() === ids.join() ? now : ids)),
    [],
  );
  const selected = chosen.length === 1 ? chosen[0]! : null;
  const [showSettings, setShowSettings] = useState(false);
  const [showHistory, setShowHistory] = useState(false);
  // The run whose problems were seen: its popup is closed, and the canvas looks as usual again.
  const [seenRun, setSeenRun] = useState<string | null>(null);
  const [showPalette, setShowPalette] = useState(() => window.innerWidth > 900);
  const components = useMemo(() => new Map(catalog.map((c) => [c.name, c])), [catalog]);
  const node = nodes?.find((n) => n.id === selected);
  const group = chosen.length > 1 ? (nodes ?? []).filter((n) => chosen.includes(n.id)) : [];

  const inspecting = !!node || group.length > 0;
  const [openTab, setOpenTab] = useState<"nodes" | "trained" | null>(null);
  useEffect(() => {
    if (!openTab) return;
    const tabs = document.querySelectorAll<HTMLButtonElement>(".palette [role=tab]");
    // Inference has two tabs, Nodes and Trained.
    const tab = tabs[openTab === "trained" ? 1 : 0];
    tab?.click();
    tab?.focus();
    setOpenTab(null);
  }, [openTab]);

  function openPalette(tab: "nodes" | "trained") {
    setShowPalette(true);
    setOpenTab(tab);
  }

  function closeInspector() {
    flow.setNodes((cards) => cards.map((c) => c.selected ? { ...c, selected: false } : c));
    choose([]);
  }

  /** Select a node and bring it into view. */
  const showNode = useCallback(
    (wanted: string) => {
      const id = cardOf(nodes ?? [], wanted); // one in a subflow is shown by the subflow
      flow.setNodes((cards) => cards.map((c) => ({ ...c, selected: c.id === id })));
      choose([id]);
      if (window.innerWidth <= 900) setShowPalette(false);
      setReveal({ id });
    },
    [choose, flow, nodes],
  );
  const lastRun = store.run;
  const problemRun =
    lastRun && !isActive(lastRun.status) && lastRun.id !== seenRun && lastRun.steps.some((s) => s.status === "failed")
      ? lastRun
      : null;

  /** A name for a new input or output of a subflow; each needs its own. */
  function portName(name: string): string | undefined {
    const word = { subflow_input: "Input", subflow_output: "Output" }[name];
    if (!word) return;
    const taken = new Set((nodes ?? []).filter(isSubflowPort).map(nodeTitle));
    let number = 1;
    while (taken.has(`${word} ${number}`)) number += 1;
    return `${word} ${number}`;
  }

  async function addNode(item: NewNode, at?: { x: number; y: number }) {
    const place = at ?? freePlace(flow, (nodes ?? []).filter((n) => !n.parent_id));
    const location = { location_x: Math.round(place.x), location_y: Math.round(place.y) };
    if (item.kind === "subflow") {
      await store.addAll(() => api.useSubflow(item.id, pid, wid, location));
      return;
    }
    if (item.kind === "saved") {
      await add(() =>
        api.createNode(pid, wid, {
          node_name: "node_loader",
          displayed_name: item.name,
          params: { saved_id: item.id, ...(item.outputs ? { outputs: item.outputs } : {}) },
          ...location,
        }),
      );
      return;
    }
    if (item.kind === "trained") {
      await add(() =>
        api.createNode(pid, wid, {
          node_name: "inference_trained",
          displayed_name: item.name,
          params: { saved_id: item.id },
          ...location,
        }),
      );
      return;
    }
    const isFile = item.kind === "file";
    const name = isFile ? "data_loader" : item.name;
    await add(() =>
      api.createNode(pid, wid, {
        node_name: name,
        displayed_name: isFile ? item.name : (portName(name) ?? components.get(name)?.displayed_name ?? name),
        params: isFile ? { dataset_path: item.name } : {},
        ...location,
      }),
    );
  }

  async function duplicate(original: ApiNode) {
    const beside = {
      location_x: (original.gui_meta?.location_x ?? 0) + 40,
      location_y: (original.gui_meta?.location_y ?? 0) + 60,
    };
    if (isSubflowCard(original)) {
      const again = await store.addSubflowAgain(original, beside, `${nodeTitle(original)} copy`);
      for (const n of nodes ?? []) {
        const copy = again?.copies.get(n.id);
        const source = n.node_name === "subflow_input" ? n.in_ports?.Value : undefined;
        if (copy && source) store.patch(copy, { in_ports: { Value: source } });
      }
      return;
    }
    await add(() =>
      api.createNode(pid, wid, {
        node_name: original.node_name,
        params: original.params ?? {},
        in_ports: original.in_ports ?? {},
        displayed_name: `${nodeTitle(original)} copy`,
        ...beside,
        ...lookOf(original),
      }),
    );
  }

  const runNow = useCallback(() => {
    (document.activeElement as HTMLElement | null)?.blur(); // saves the field being edited
    void start();
  }, [start]);
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (!nodes?.length || running || store.starting || !canRun || onPage || !runShortcut(event)) return;
      event.preventDefault();
      runNow();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [canRun, nodes?.length, onPage, running, runNow, store.starting]);

  const { undo, redo } = store;
  useEffect(() => {
    // By the key's place, so it also works with an Arabic layout.
    const onKey = (event: KeyboardEvent) => {
      if (!(event.ctrlKey || event.metaKey) || event.altKey || onPage || document.querySelector("dialog[open]")) return;
      const again = event.code === "KeyY" || (event.code === "KeyZ" && event.shiftKey);
      if (!again && event.code !== "KeyZ") return;
      // A text field undoes its own typing.
      if ((event.target as Element).closest?.("textarea, input:not([type=checkbox], [type=radio], [type=range])")) return;
      event.preventDefault();
      (again ? redo : undo)();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onPage, redo, undo]);

  return (
    <div className="bench">
      <header className="topbar">
        <div className="project-bar">
          <Link to={home.path} className="button quiet crumb" aria-label={home.all} title={home.all}>
            <Icon name="back" />
            <span>{home.name}</span>
          </Link>
          <span className="crumb-slash" aria-hidden="true">/</span>
          <strong className="project-name" dir="auto">
            {project.name}
          </strong>
          {home.mark && <span className="subflow-mark">{home.mark}</span>}
          {onServer && <span className="subflow-mark">On the server</span>}
          {!isInference && <SyncMark project={project} />}
          <HeaderEnd />
        </div>
        <div className="workflow-bar">
          {isSubflow && <SubflowUses id={pid} />}
          {project.kind === "project" && <WorkflowTabs workflow={workflow} workflows={props.workflows} />}
          {hasEndpoint && (
            <nav className="workflow-tabs" aria-label="Parts of the flow">
              {[["Flow", ""], ["Examples", "?tab=examples"], ["Endpoint", "?tab=endpoint"], ["Monitoring", "?tab=monitoring"]].map(([name, at]) => {
                const current = at === (onPage ? `?tab=${page}` : "") ? "page" : undefined;
                return (
                  <div key={name} className="workflow-tab plain" aria-current={current}>
                    <Link to={`${flowPath}/${pid}${at}`} aria-current={current} onClick={() => choose([])}>
                      <Icon name={PART_ICONS[name!]!} />
                      {name}
                    </Link>
                  </div>
                );
              })}
            </nav>
          )}
          <div className="workflow-state">
            <RunState store={store} />
            {store.saveState === "failed" ? (
              <button className="link save-state failed" onClick={() => setRecovering(true)}>Not saved</button>
            ) : (
              <span className={`save-state ${store.saveState}`} role="status">
                {store.saveState !== "saving" && <Icon name="check" />}
                {store.saveState === "saving" ? "Saving…" : "Saved"}
              </span>
            )}
          </div>
          {!onPage && <div className="undo-buttons" role="group" aria-label="Undo and redo">
            <button className="icon-button" aria-label="Undo" disabled={!store.undoable} onClick={undo}
              title={store.undoable ? `Undo: ${store.undoable} (Ctrl+Z)` : "Nothing to undo"}>
              <Icon name="undo" />
            </button>
            <button className="icon-button" aria-label="Redo" disabled={!store.redoable} onClick={redo}
              title={store.redoable ? `Redo: ${store.redoable} (Ctrl+Shift+Z)` : "Nothing to redo"}>
              <Icon name="redo" />
            </button>
          </div>}
          {!onPage && (
            <button className="button quiet" onClick={() => setShowHistory(true)}>
              <Icon name="history" />
              History
            </button>
          )}
          {isSubflow && <Publish id={pid} store={store} onShow={showNode} />}
          {isInference && <PublishInference id={pid} store={store} />}
          {canRun && !isInference && <RunPlaceMenu project={project} value={runPlace} />}
          {onPage ? null : running ? (
            <button className="button danger" onClick={() => void store.cancel()}>
              <Icon name="stop" />
              {store.run?.status === "cancelling" ? "Stop now" : "Stop"}
            </button>
          ) : !canRun ? (
            <span className="hint" title="This server keeps and edits workflows. It does not run them.">
              Running is off
            </span>
          ) : (
            <button
              className="button primary"
              disabled={!nodes?.length || store.starting || store.saveState === "failed"}
              aria-disabled={store.invalid || undefined}
              title={isInference ? "Answers the sample of the Request (Ctrl+Enter)" : "Runs everything that is new or has changed (Ctrl+Enter)"}
              onClick={runNow}
            >
              <Icon name="play" />
              {store.starting && store.place === "there" ? "Sending…" : isInference ? "Try" : "Run"}
            </button>
          )}
        </div>
      </header>
      {onPage ? (page === "examples" ? <ExamplesPage key={pid} id={pid} store={store} /> : page === "monitoring" ? <MonitoringPage key={pid} id={pid} /> : <EndpointPage key={pid} id={pid} name={project.name} store={store} />) : <div className={`work${showPalette ? " with-palette" : ""}${inspecting ? " with-inspector" : ""}`}>
        {showPalette && (
          <Palette pid={pid} wid={wid} kind={project.kind} components={catalog} onAdd={(item) => {
            if (window.innerWidth <= 900) setShowPalette(false);
            void addNode(item);
          }} />
        )}
        <main className="stage">
          {!!nodes?.length && !isInference && <ConnectHint connected={nodes.some((n) => Object.keys(n.in_ports ?? {}).length > 0)} />}
          <button
            className="palette-toggle"
            aria-expanded={showPalette}
            aria-label={showPalette ? "Hide nodes" : "Add node"}
            title={showPalette ? "Hide nodes" : "Add node"}
            onClick={() => showPalette ? setShowPalette(false) : openPalette("nodes")}
          >
            {showPalette ? (
              <svg viewBox="0 0 16 16" aria-hidden="true"><path d="M10 3.5 5.5 8l4.5 4.5" /></svg>
            ) : (
              <><Icon name="plus" /><span className="add-label">Add node</span></>
            )}
          </button>
          {store.error ? (
            <p className="notice">{errorText(store.error)}</p>
          ) : nodes ? (
            <Canvas
              store={store}
              components={components}
              alerting={!!problemRun}
              reveal={reveal}
              onSelect={choose}
              onDropNew={(item, at) => void addNode(item, at)}
            />
          ) : (
            <p className="notice">Opening…</p>
          )}
          {nodes?.some((n) => components.get(n.node_name)?.category_name === "networks") && (
            <TorchNotice onSettings={() => setShowSettings(true)} />
          )}
          {showSettings && <SettingsDialog first="compute" onClose={() => setShowSettings(false)} />}
          {!inspecting && nodes && needsFirstNode(project.kind, nodes) && (
            <div className="first-node">
              <p>{isInference
                ? "Connect Request and a trained model to Model Predictor, then connect its predictions to Response. Enter a sample in Request and choose Try."
                : "Add a node between Input and Output. Connect test data to Input for a trial run. Published versions take input from the workflow."}</p>
              <button className="button primary" onClick={() => openPalette(isInference ? "trained" : "nodes")}>
                {isInference ? "Choose trained model" : "Add first node"}
              </button>
            </div>
          )}
          {nodes?.length === 0 && isInference && (
            <div className="empty-canvas">
              <h2>Start with a request</h2>
              <p>It says what a program sends. Connect it to what was trained, and the result to a Response.</p>
              <button
                className="button primary"
                onClick={() => void addNode({ kind: "component", name: "inference_request" })}
              >
                Add a request
              </button>
            </div>
          )}
          {nodes?.length === 0 && !isInference && (
            <div className="empty-canvas">
              <h2>Start with data</h2>
              <p>Add a data loader, then connect it to the nodes that should use it.</p>
              <button
                className="button primary"
                onClick={() => void addNode({ kind: "component", name: "data_loader" })}
              >
                Add a data loader
              </button>
            </div>
          )}
          {problemRun && (
            <ProblemsPopup
              key={problemRun.id}
              run={problemRun}
              nodes={nodes ?? []}
              onShow={showNode}
              onClose={() => setSeenRun(problemRun.id)}
            />
          )}
        </main>
        {inspecting && (
          <div className="inspector-panel">
            <button className="icon-button close-inspector" aria-label="Close inspector" title="Close inspector" onClick={closeInspector}>
              <svg viewBox="0 0 16 16" aria-hidden="true"><path d="M3 3l10 10M13 3 3 13" /></svg>
            </button>
            {group.length > 0 && <SelectionInspector nodes={group} store={store} inSubflow={project.kind !== "project"} onShow={showNode} />}
            {node && isSubflowCard(node) && (
              <SubflowInspector key={node.id} node={node} store={store} components={components} onDuplicate={() => void duplicate(node)} />
            )}
            {node && !isSubflowCard(node) && (
              <Inspector
                key={node.id}
                node={node}
                component={componentOf(components, node)}
                store={store}
                onDuplicate={() => void duplicate(node)}
                canSave={!isInference}
                inferenceName={project.kind === "project" ? project.name : undefined}
              />
            )}
          </div>
        )}
      </div>}
      <SendFiles store={store} />
      {recovering && <RecoverChanges store={store} onClose={() => setRecovering(false)} />}
      {showHistory && <History store={store} subflow={isSubflow ? project : undefined} inference={isInference && !hasEndpoint} onClose={() => setShowHistory(false)} onShowNode={showNode} />}
    </div>
  );
}

export function needsFirstNode(kind: Project["kind"], nodes: ApiNode[]) {
  if (kind === "project" || !nodes.length) return false;
  return nodes.every(kind === "inference" ? isInferenceEnd : isSubflowPort) &&
    nodes.every((n) => !Object.keys(n.in_ports ?? {}).length);
}

export function runShortcut(event: KeyboardEvent) {
  if (event.defaultPrevented || event.repeat || event.key !== "Enter" || !(event.ctrlKey || event.metaKey)) return false;
  return !document.querySelector("dialog[open], [role=dialog]") &&
    !(event.target as Element | null)?.closest?.("textarea, input, select, [contenteditable], [role=textbox]");
}

function RecoverChanges({ store, onClose }: { store: WorkflowStore; onClose: () => void }) {
  const [reload, setReload] = useState(false);
  return (
    <FormDialog
      title="Changes not saved"
      submit={reload ? "Reload" : "Retry"}
      danger={reload}
      onClose={onClose}
      onSubmit={reload ? store.discard : store.retry}
    >
      <p role="alert">{store.saveError}</p>
      <label className="field check">
        <input type="checkbox" checked={reload} onChange={(e) => setReload(e.target.checked)} />
        Discard unsaved changes and reload the saved workflow
      </label>
    </FormDialog>
  );
}

/** The middle of the visible canvas, moved down past nodes that are already there. */
function freePlace(flow: ReturnType<typeof useReactFlow>, nodes: ApiNode[]) {
  const area = document.querySelector(".canvas")?.getBoundingClientRect();
  if (!area) return { x: 0, y: 0 };
  const place = flow.screenToFlowPosition({ x: area.x + area.width / 2 - 100, y: area.y + area.height / 3 });
  const taken = () =>
    nodes.some(
      ({ gui_meta }) =>
        Math.abs((gui_meta?.location_x ?? 0) - place.x) < 210 &&
        Math.abs((gui_meta?.location_y ?? 0) - place.y) < 200,
    );
  while (taken()) place.y += 40;
  return place;
}

export function RunState({ store: { run, nodes } }: { store: WorkflowStore }) {
  if (!run) return null;
  const current = run.steps.filter((s) => s.status === "running");
  const names = current
    .flatMap((s) => nodes?.find((n) => n.id === s.node_id) ?? [])
    .map((n) => placeTitle(nodes ?? [], n));
  const failed = run.steps.filter((s) => s.status === "failed").length;
  let text = RUN_WORDS[run.status];
  const active = isActive(run.status);
  const over = run.steps.filter((s) => s.status !== "pending" && s.status !== "running").length;
  if (run.status === "running" && names.length) text = `Running ${names.join(", ")}`;
  if (run.status === "completed_with_errors" && failed) {
    text = `${failed} ${failed === 1 ? "node" : "nodes"} failed`;
  }
  return (
    <>
      <span className={`run-word ${run.status}`} role="status" title={run.error ?? text}>
        {text}
      </span>
      {active && run.started_at && (
        <span className="run-time">
          {!!run.to_run && `${over} of ${run.to_run} · `}
          <Elapsed since={run.started_at} ahead={run.ahead} />
        </span>
      )}
      {!active && run.seconds != null && <span className="run-time">{timeText(run.seconds)}</span>}
    </>
  );
}
