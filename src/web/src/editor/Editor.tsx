import { useQuery } from "@tanstack/react-query";
import { ReactFlowProvider, useReactFlow } from "@xyflow/react";
import { useCallback, useEffect, useMemo, useState } from "react";
import { Link, Navigate, useLocation, useParams, useSearchParams } from "react-router";
import { AccountMenu } from "../Account";
import { RunsBell } from "../Notifications";
import { useAccount } from "../App";
import { type Api, api as here, type ApiNode, type Component, isActive, type Project, type Workflow } from "../api";
import { useApi, useFlowPlace } from "../where";
import { cardOf, componentOf, isSubflow as isSubflowCard, isSubflowPort, lookOf, nodeTitle, placeTitle, timeText } from "../graph";
import { TorchNotice } from "../Installation";
import { SettingsDialog } from "../Settings";
import { SyncMark } from "../Sync";
import { errorText, FormDialog, Mark } from "../ui";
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
const HOMES = {
  project: { path: "/", all: "All projects", mark: "" },
  subflow: { path: "/subflows", all: "All subflows", mark: "Subflow" },
  inference: { path: "/inference", all: "All inference flows", mark: "Inference" },
};

const UNDO = "M6 3 3 6l3 3 M3 6h6.2a3.6 3.6 0 0 1 0 7.2H6";

export default function Editor() {
  const api = useApi();
  const { projectId = "", workflowId } = useParams();
  const { pathname } = useLocation();
  const { path: flowPath } = useFlowPlace();
  const project = useQuery({ queryKey: ["project", projectId], queryFn: () => api.project(projectId) });
  const workflows = useQuery({ queryKey: ["workflows", projectId], queryFn: () => openWorkflows(api, projectId) });
  const components = useQuery({ queryKey: ["components"], queryFn: here.components, staleTime: Infinity });
  useEffect(() => {
    if (project.data) document.title = `${project.data.name} – AI-NO`;
    return () => {
      document.title = "AI-NO";
    };
  }, [project.data]);

  const error = project.error ?? workflows.error ?? components.error;
  if (error) {
    return (
      <div className="notice">
        <p>{errorText(error)}</p>
        <Link to="/">Back to projects</Link>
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
  const flow = useReactFlow();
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

  // Opening the inspector narrows the canvas: keep the selected node in sight.
  useEffect(() => {
    if (!selected) return;
    const frame = requestAnimationFrame(() => {
      const area = document.querySelector(".stage")?.getBoundingClientRect();
      const card = document.querySelector(`.react-flow__node[data-id="${selected}"]`)?.getBoundingClientRect();
      const panel = document.querySelector(".inspector")?.getBoundingClientRect();
      if (!area || !card) return;
      const bottom = Math.min(area.bottom, panel && panel.left < area.right ? panel.top : Infinity);
      const x = Math.min(0, area.right - card.right - 24);
      const y = Math.min(0, bottom - card.bottom - 24);
      const view = flow.getViewport();
      if (x || y) void flow.setViewport({ ...view, x: view.x + x, y: view.y + y }, { duration: 200 });
    });
    return () => cancelAnimationFrame(frame);
  }, [flow, selected]);

  /** Select a node and bring it into view. */
  const showNode = useCallback(
    (wanted: string) => {
      const id = cardOf(nodes ?? [], wanted); // one in a subflow is shown by the subflow
      flow.setNodes((cards) => cards.map((c) => ({ ...c, selected: c.id === id })));
      choose([id]);
      // Once the inspector has opened and narrowed the canvas, centre the node at the same zoom.
      setTimeout(() => {
        const card = flow.getInternalNode(id);
        if (!card) return;
        const { x, y } = card.internals.positionAbsolute;
        const { width = 0, height = 0 } = card.measured;
        void flow.setCenter(x + width / 2, y + height / 2, { zoom: flow.getZoom(), duration: 300 });
      }, 80);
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
          <Link
            to={home.path}
            className="brand"
            aria-label={home.all}
            title={home.all}
          >
            <Mark />
          </Link>
          <strong className="project-name" dir="auto">
            {project.name}
          </strong>
          {home.mark && <span className="subflow-mark">{home.mark}</span>}
          {onServer && <span className="subflow-mark">On the server</span>}
          {!isInference && <SyncMark project={project} />}
          <div className="header-end">
            <RunsBell />
            <AccountMenu />
          </div>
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
                {store.saveState === "saving" ? "Saving…" : "Saved"}
              </span>
            )}
          </div>
          {!onPage && <div className="undo-buttons" role="group" aria-label="Undo and redo">
            <button className="icon-button" aria-label="Undo" disabled={!store.undoable} onClick={undo}
              title={store.undoable ? `Undo: ${store.undoable} (Ctrl+Z)` : "Nothing to undo"}>
              <svg viewBox="0 0 16 16" aria-hidden="true"><path d={UNDO} /></svg>
            </button>
            <button className="icon-button" aria-label="Redo" disabled={!store.redoable} onClick={redo}
              title={store.redoable ? `Redo: ${store.redoable} (Ctrl+Shift+Z)` : "Nothing to redo"}>
              <svg viewBox="0 0 16 16" aria-hidden="true" transform="scale(-1 1)"><path d={UNDO} /></svg>
            </button>
          </div>}
          {!onPage && (
            <button className="button quiet" onClick={() => setShowHistory(true)}>
              History
            </button>
          )}
          {isSubflow && <Publish id={pid} store={store} />}
          {isInference && <PublishInference id={pid} store={store} />}
          {canRun && !isInference && <RunPlaceMenu project={project} value={runPlace} />}
          {onPage ? null : running ? (
            <button className="button danger" onClick={() => void store.cancel()}>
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
              {store.starting && store.place === "there" ? "Sending…" : isInference ? "Try" : "Run"}
            </button>
          )}
        </div>
      </header>
      {onPage ? (page === "examples" ? <ExamplesPage key={pid} id={pid} store={store} /> : page === "monitoring" ? <MonitoringPage key={pid} id={pid} /> : <EndpointPage key={pid} id={pid} name={project.name} store={store} />) : <div className={`work${showPalette ? " with-palette" : ""}${node || group.length ? " with-inspector" : ""}`}>
        {showPalette && (
          <Palette pid={pid} wid={wid} kind={project.kind} components={catalog} onAdd={(item) => void addNode(item)} />
        )}
        <main className="stage">
          <button
            className="palette-toggle"
            aria-expanded={showPalette}
            aria-label={showPalette ? "Hide nodes" : "Show nodes"}
            title={showPalette ? "Hide nodes" : "Show nodes"}
            onClick={() => setShowPalette(!showPalette)}
          >
            {/* Points the way the panel will go. */}
            <svg viewBox="0 0 16 16" aria-hidden="true">
              <path d={showPalette ? "M10 3.5 5.5 8l4.5 4.5" : "M6 3.5 10.5 8 6 12.5"} />
            </svg>
          </button>
          {store.error ? (
            <p className="notice">{errorText(store.error)}</p>
          ) : nodes ? (
            <Canvas
              store={store}
              components={components}
              alerting={!!problemRun}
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
      </div>}
      <SendFiles store={store} />
      {recovering && <RecoverChanges store={store} onClose={() => setRecovering(false)} />}
      {showHistory && <History store={store} subflow={isSubflow ? project : undefined} inference={isInference && !hasEndpoint} onClose={() => setShowHistory(false)} onShowNode={showNode} />}
    </div>
  );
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

function RunState({ store: { run, nodes } }: { store: WorkflowStore }) {
  if (!run) return null;
  const names = run.steps
    .filter((s) => s.status === "pending" || s.status === "running")
    .flatMap((s) => nodes?.find((n) => n.id === s.node_id) ?? [])
    .map((n) => placeTitle(nodes ?? [], n));
  const failed = run.steps.filter((s) => s.status === "failed").length;
  let text = RUN_WORDS[run.status];
  const active = isActive(run.status);
  const over = run.steps.length - names.length;
  if (run.status === "running" && names.length) text = `Running ${names.join(", ")}`;
  if (run.status === "completed_with_errors" && failed) {
    text = `${failed} ${failed === 1 ? "node" : "nodes"} failed`;
  }
  return (
    <>
      <span className={`run-word ${run.status}`} role="status" title={run.error ?? undefined}>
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
