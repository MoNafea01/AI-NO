import { msg, useT } from "../i18n";
import { componentName, typeName } from "../i18n/nodes";
import {
  Background,
  BackgroundVariant,
  type Connection as FlowConnection,
  ControlButton,
  Controls,
  type Edge,
  getNodesBounds,
  MiniMap,
  Panel,
  type Rect,
  ReactFlow,
  useEdgesState,
  useNodesInitialized,
  useNodesState,
  useOptionsStore,
  useReactFlow,
  useReactFlowStoreApi,
  useViewportStore,
} from "@xyflow/react";
import { useQuery } from "@tanstack/react-query";
import { type DragEvent, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useAppearance } from "../appearance";
import { type ApiNode, type Component } from "../api";
import { useApi } from "../where";
import {
  componentOf, type Connection, connections, describe, directionOf, findOutput, inputLayout, inputPorts, missingInputs,
  mainOutput, outdated, outputLayout, outputPorts, recomputedIn, reusedIn, type Turn, turned,
  cables, type Carries, carries as carriedBy, subflowKinds, subflowParts, subflowStatus, isMarked, isSubflow, type Marker, markersOf, nodeTitle, portLabel, runningSteps,
  realConnection, roomAround, savedKindsOf, toFillIn, WHOLE_CANVAS, whyNot,
} from "../graph";
import { FormDialog, useToast } from "../ui";
import { DRAG_TYPE, type NewNode } from "./dnd";
import { MarkerActions, MarkerPicker } from "./Markers";
import { type CardNode, NodeCard } from "./NodeCard";
import { trainedQuery } from "./InferenceNodes";
import { savedQuery } from "./Saved";
import { TurnButtons, useTurnKeys } from "./Turning";
import type { WorkflowStore } from "./useWorkflow";
import { Wire, type WireEdge } from "./Wire";
import "./canvas-layout.css";

/** Leave the top row for the turn buttons and the bottom row for navigation. */
export function canvasView(bounds: Rect, width: number, height: number, edit = false) {
  const available = Math.max(1, height - (edit ? 124 : 144));
  const fit = Math.min(1, Math.max(1, width - 48) / bounds.width, available / bounds.height);
  const zoom = edit ? Math.max(0.9, fit) : fit;
  return {
    x: width / 2 - (bounds.x + bounds.width / 2) * zoom,
    y: height / 2 - (bounds.y + bounds.height / 2) * zoom,
    zoom,
  };
}

/** The view moved left and up until the node is inside the canvas, or nothing if it already is. */
export function keptInSight(bounds: Rect, view: { x: number; y: number; zoom: number }, width: number, height: number) {
  const x = Math.min(0, width - 24 - view.x - (bounds.x + bounds.width) * view.zoom);
  const y = Math.min(0, height - 24 - view.y - (bounds.y + bounds.height) * view.zoom);
  return x || y ? { ...view, x: view.x + x, y: view.y + y } : null;
}

export function portOptions(cards: CardNode[], side: "inputs" | "outputs") {
  return cards.flatMap(({ id, data }, i) => data[side].map((port) => ({
    id, key: port.key, value: JSON.stringify([id, port.key]),
    label: `${i + 1}. ${data.title} — ${portLabel(port.name)}`,
  })));
}

function ConnectPorts({ cards, nodes, check, connect, close }: {
  cards: CardNode[];
  nodes: ApiNode[];
  check: (c: Connection) => string | null;
  connect: (c: Connection) => void;
  close: () => void;
}) {
  const outputs = portOptions(cards, "outputs");
  const inputs = portOptions(cards, "inputs");
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const source = outputs.find((p) => p.value === from);
  const target = inputs.find((p) => p.value === to);
  const cable = source && target && realConnection(nodes, {
    source: source.id, sourcePort: source.key, target: target.id, input: target.key,
  });
  const reason = cable && check(cable);
  const used = cable && nodes.find((n) => n.id === cable.target)?.in_ports?.[cable.input];
  return (
    <FormDialog title={msg.canvas.connectPorts} submit={used ? msg.canvas.replaceConnection : msg.canvas.connect} blocked={!cable || !!reason}
      onClose={close} onSubmit={async () => { if (cable && !reason) connect(cable); }}>
      <div className="canvas-ports">
        <label className="field">{msg.canvas.output}
          <select value={from} onChange={(e) => setFrom(e.target.value)}>
            <option value="">{msg.canvas.chooseAnOutput}</option>
            {outputs.map((p) => <option key={p.value} value={p.value}>{p.label}</option>)}
          </select>
        </label>
        <label className="field">{msg.canvas.input}
          <select value={to} onChange={(e) => setTo(e.target.value)}>
            <option value="">{msg.canvas.chooseAnInput}</option>
            {inputs.map((p) => <option key={p.value} value={p.value}>{p.label}</option>)}
          </select>
        </label>
        {reason && <p role="alert">{reason}</p>}
      </div>
    </FormDialog>
  );
}

/** What dragging the empty canvas does. */
const MODES = [
  {
    selecting: false,
    get label() { return msg.canvas.moveTheCanvas; },
    get title() { return msg.canvas.moveTheCanvasBy; },
    paths: ["M5 9V4.2a1.1 1.1 0 0 1 2.2 0V8 M7.2 7.5V2.8a1.1 1.1 0 0 1 2.2 0v4.7 M9.4 7.5V3.6a1.1 1.1 0 0 1 2.2 0V8 M11.6 8V5.4a1.1 1.1 0 0 1 2.2 0v4.4c0 2.8-1.7 4.7-4.4 4.7-2.2 0-3.3-.9-4.3-2.6L2.7 8.9a1.1 1.1 0 0 1 1.8-1.2L5 8.4"],
  },
  {
    selecting: true,
    get label() { return msg.canvas.selectNodes; },
    get title() { return msg.canvas.selectNodesByDragging; },
    paths: ["M2 4.5V2h2.5 M7 2h2 M11.5 2H14v2.5 M2 7v2 M2 11.5V14h2.5 M14 7v0.5", "M8 8l6 2.2-2.6 1.2L10.2 14z"],
  },
];
const nodeTypes = { card: NodeCard };
const edgeTypes = { wire: Wire };

const asDrawn = (c: FlowConnection | Edge): Connection => ({
  source: c.source,
  sourcePort: c.sourceHandle ?? "",
  target: c.target,
  input: c.targetHandle ?? "",
});

/** Keeps the nodes in reach. Apart from the canvas, as it is drawn again with every change of the zoom. */
function CanvasEdge({ nodes }: { nodes: ApiNode[] }) {
  const width = useViewportStore((s) => s.width / s.transform[2]);
  const height = useViewportStore((s) => s.height / s.transform[2]);
  const setExtent = useOptionsStore((s) => s.setTranslateExtent);
  useEffect(() => {
    if (width && height) setExtent(roomAround(nodes, width, height));
  }, [height, nodes, setExtent, width]);
  return null;
}

export function Canvas(props: {
  store: WorkflowStore;
  components: Map<string, Component>;
  reveal: { id: string } | null;
  onSelect: (ids: string[]) => void;
  onDropNew: (item: NewNode, at: { x: number; y: number }) => void;
  /** The last run's problems are on show. */
  alerting: boolean;
}) {
  const api = useApi();
  const { store, components, onSelect, onDropNew } = props;
  const { theme } = useAppearance();
  const { connect, disconnect, patch, remove, results, showAsMarkers } = store;
  const nodes = useMemo(() => store.nodes ?? [], [store.nodes]);
  const toConnection = (c: FlowConnection | Edge) => realConnection(nodes, asDrawn(c));
  const flow = useReactFlow();
  // While a box is drawn around nodes: opening the side panel now would move them under the pointer.
  const boxing = useRef(false);
  const [selecting, setSelecting] = useState(false);
  const toast = useToast();
  const saved = useQuery(savedQuery(api, store.pid, store.wid)).data;
  const usesTrained = nodes.some((n) => n.node_name === "inference_trained");
  const trained = useQuery({ ...trainedQuery(api, store.pid), enabled: usesTrained }).data;
  const savedKinds = useMemo(
    () => new Map([...savedKindsOf(saved ?? []), ...(trained ?? []).flatMap((t) => (t.id ? [[t.id, t.port_type] as const] : []))]),
    [saved, trained],
  );
  const usesSubflows = nodes.some(isSubflow);
  const published = useQuery({ queryKey: ["subflows"], queryFn: api.subflows, enabled: usesSubflows }).data;
  const [cards, setCards, onCardsChange] = useNodesState<CardNode>([]);
  const [wires, setWires, onWiresChange] = useEdgesState<WireEdge>([]);
  const [connecting, setConnecting] = useState(false);
  const measured = useNodesInitialized();
  const width = useViewportStore((s) => s.width);
  const height = useViewportStore((s) => s.height);
  const [view, setView] = useState<"open" | "fit" | "edit" | "manual">(nodes.length ? "open" : "manual");
  const manual = useCallback(() => setView("manual"), []);
  const chosen = cards.filter((c) => c.selected);
  const focus = chosen[0] ?? cards[0];
  const selected = chosen.length === 1 ? focus?.id : undefined;
  // Asked to show a node: go to it.
  useEffect(() => {
    if (props.reveal) setView("edit");
  }, [props.reveal]);
  // A panel that opens narrows the canvas. A view set by hand moves only as far as keeps the node in sight.
  useEffect(() => {
    const card = selected ? flow.getInternalNode(selected) : undefined;
    if (view !== "manual" || !card || card.dragging) return;
    const moved = keptInSight(getNodesBounds([card]), flow.getViewport(), width, height);
    const still = matchMedia("(prefers-reduced-motion: reduce)").matches;
    if (moved) void flow.setViewport(moved, { duration: still ? 0 : 200 });
  }, [flow, selected, width, height]);
  const overview = canvasView(getNodesBounds(cards), width, height);
  const fitting = view === "fit" || (view === "open" && (width >= 760 || overview.zoom >= 0.9));
  const { x, y, zoom } = fitting || !focus ? overview : canvasView(getNodesBounds([focus]), width, height, true);
  // Keep fitting when a panel opens, until the user moves the view. Never move a newly dropped first card.
  useEffect(() => {
    if (!measured || !width || !height || view === "manual") return;
    if (view === "open") setView(fitting ? "fit" : "edit");
    void flow.setViewport({ x, y, zoom });
  }, [flow, measured, width, height, view, fitting, x, y, zoom]);

  const turn = useCallback(
    (ids: string[], how: Turn) => {
      for (const node of nodes.filter((n) => ids.includes(n.id))) {
        const direction = turned(directionOf(node), how);
        if (direction !== directionOf(node)) patch(node.id, { direction });
      }
    },
    [nodes, patch],
  );
  useTurnKeys(
    useCallback((how) => turn(flow.getNodes().filter((n) => n.selected).map((n) => n.id), how), [flow, turn]),
  );

  // ── Markers ──
  const { optionsStore: canvas } = useReactFlowStoreApi();
  const [lit, setLit] = useState<string[]>([]);
  const [picking, setPicking] = useState<{ at: { x: number; y: number }; markers: Marker[]; target: string; input: string } | null>(null);
  const followed = useRef(""); // the cable last gone along
  const markerActions = useMemo(
    () => ({
      lit,
      light: setLit,
      follow: (ids: string[], to: "source" | "target") => {
        manual();
        const id = ids[(ids.indexOf(followed.current) + 1) % ids.length]!;
        followed.current = id;
        canvas.getState().addSelectedEdges([id]);
        // After the side panel had the time to close, which moves the middle.
        setTimeout(() => {
          const edge = flow.getEdge(id);
          const node = edge && flow.getInternalNode(edge[to]);
          if (!node) return;
          const { x, y } = node.internals.positionAbsolute;
          const { width = 0, height = 0 } = node.measured;
          const still = matchMedia("(prefers-reduced-motion: reduce)").matches;
          void flow.setCenter(x + width / 2, y + height / 2, { zoom: Math.max(0.7, flow.getZoom()), duration: still ? 0 : 400 });
        }, 60);
      },
      select: (ids: string[]) => {
        const id = ids.includes(followed.current) ? followed.current : ids[0]!;
        canvas.getState().addSelectedEdges([id]);
      },
      show: (id: string, asMarkers: boolean) => {
        const edge = flow.getEdge(id);
        if (!edge) return;
        showAsMarkers(realConnection(nodes, asDrawn(edge)), asMarkers);
        canvas.getState().unselectNodesAndEdges();
        setLit([]);
      },
    }),
    [canvas, flow, lit, manual, nodes, showAsMarkers],
  );
  const stopPicking = useCallback(() => setPicking(null), []);

  /** An empty input was clicked: offer the markers it can take. */
  function pick(event: MouseEvent | TouchEvent, id: string, handle: string) {
    const { target, input } = realConnection(nodes, { source: "", sourcePort: "", target: id, input: handle });
    if (nodes.find((n) => n.id === target)?.in_ports?.[input]) return;
    const fitting = [...markersOf(nodes, components, savedKinds).values()].filter(
      (m) => !whyNot(nodes, components, { ...m, target, input }, savedKinds),
    );
    if (!fitting.length) return;
    const port = (event.target as Element).getBoundingClientRect();
    const at = flow.screenToFlowPosition({ x: port.left + port.width / 2, y: port.top + port.height / 2 });
    setPicking({ at, markers: fitting, target, input });
    // The click also began a cable, to end at the next port clicked.
    setTimeout(() => canvas.getState().updateConnectionClickStart(null));
  }

  const words = useT(); // the cards say things in the language in use
  useEffect(() => {
    const links = connections(nodes);
    const subflows = subflowParts(nodes);
    const old = outdated(nodes);
    const through = subflowKinds(nodes, components, savedKinds);
    /** An input or output of a subflow looks like what goes through it. */
    const like = <T extends { carries: Carries }>(id: string, ports: T[]): T[] => {
      const kind = through.get(id);
      return kind ? ports.map((p) => ({ ...p, carries: carriedBy(kind) })) : ports;
    };
    const reused = reusedIn(store.run, nodes);
    const recomputed = recomputedIn(store.run);
    const working = runningSteps(store.run);
    const used = new Map(nodes.map((n) => [n.id, new Set<string>()]));
    for (const c of links) used.get(c.source)!.add(c.sourcePort);
    const shownLayout = new Map(
      nodes.map((n) => [n.id, outputLayout(n, componentOf(components, n, savedKinds), used.get(n.id)!)]),
    );
    setCards((previous) => {
      const before = new Map(previous.map((c) => [c.id, c]));
      const ofSubflow = (node: ApiNode): CardNode => {
        const { inputs, outputs, steps, all } = subflows.get(node.id)!;
        const known = before.get(node.id);
        const port = (n: ApiNode) => ({ name: nodeTitle(n), carries: carriedBy(through.get(n.id)!) });
        const given = outputs.map((n) => ({ key: n.id, ...port(n) }));
        const open = inputs.filter((n) => !n.in_ports?.Value).map((n) => portLabel(nodeTitle(n)));
        const [only] = outputs;
        const status = subflowStatus(all);
        const latest = published?.find((f) => f.id === node.params?.subflow_id)?.version?.number ?? 0;
        const version = Number(node.params?.version);
        return {
          ...known,
          id: node.id,
          type: "card" as const,
          position: known?.dragging
            ? known.position
            : { x: node.gui_meta?.location_x ?? 0, y: node.gui_meta?.location_y ?? 0 },
          data: {
            node: { ...node, status },
            title: nodeTitle(node),
            kind: msg.canvas.subflowVersion(version, latest > version ? msg.canvas.isAvailable(latest) : ""),
            carries: given[0]?.carries ?? "data",
            inputs: inputs.map((n) => ({ key: n.id, ...port(n) })),
            outputs: given,
            inputLayout: 0,
            outputLayout: 0,
            result: outputs.length === 1 ? results.get(only!.id) : undefined,
            todo: open.length ? msg.canvas.connect2(open.join(", ")) : "",
            outdated: all.some((n) => old.has(n.id)),
            reused: all.every((n) => reused.has(n.id)),
            recomputed: undefined,
            progress: msg.canvas.of(steps.filter((n) => n.status === "completed").length, steps.length),
            working: undefined,
            alert: props.alerting,
          },
        };
      };
      return nodes.filter((n) => !n.parent_id).map((node) => {
        if (isSubflow(node)) return ofSubflow(node);
        const component = componentOf(components, node, savedKinds);
        const inLayout = inputLayout(node, component);
        const outLayout = shownLayout.get(node.id)!;
        const missing = missingInputs(node, component);
        const known = before.get(node.id);
        const saved = { x: node.gui_meta?.location_x ?? 0, y: node.gui_meta?.location_y ?? 0 };
        const kind = component ? componentName(component) : node.node_name;
        const name = node.gui_meta?.displayed_name;
        return {
          ...known,
          id: node.id,
          type: "card" as const,
          position: known?.dragging ? known.position : saved,
          data: {
            node,
            title: !name || name === node.node_name || typeName(node.node_name, name) ? kind : name,
            kind,
            carries: like(node.id, [{ carries: mainOutput(component, outLayout) }])[0]!.carries,
            inputs: like(node.id, inputPorts(component, inLayout, Object.keys(node.in_ports ?? {}), node.gui_meta?.input_order)),
            outputs: like(node.id, outputPorts(component, outLayout, used.get(node.id), node.gui_meta?.output_order)),
            inputLayout: inLayout,
            outputLayout: outLayout,
            result: results.get(node.id),
            todo: toFillIn(node) || (missing.length ? msg.canvas.connect2(missing.join(", ")) : ""),
            outdated: old.has(node.id),
            reused: reused.has(node.id),
            recomputed: recomputed.get(node.id),
            progress: undefined,
            working: working.has(node.id) ? { step: working.get(node.id)!, run: store.run! } : undefined,
            alert: props.alerting,
          },
        };
      });
    });
    setWires((previous) => {
      const before = new Map(previous.map((w) => [w.id, w]));
      const byId = new Map(nodes.map((n) => [n.id, n]));
      const all = cables(nodes);
      const markers = markersOf(nodes, components, savedKinds);
      const idOf = (c: Connection) => `${c.target}:${c.input}`;
      const marked = all.map(({ real }) => real).filter((c) => isMarked(byId.get(c.target), c.input));
      return all.map(({ real: c, ...drawn }) => {
        const id = idOf(c);
        const marker = isMarked(byId.get(c.target), c.input) && markers.get(`${c.source}:${c.sourcePort}`);
        const source = byId.get(c.source)!;
        const component = componentOf(components, source, savedKinds);
        const kind = through.get(c.source);
        const carries = carriedBy(kind ?? findOutput(component, c.sourcePort)?.type ?? "data");
        const shown = source.parent_id
          ? subflows.get(source.parent_id)!.outputs.map((n) => n.id)
          : outputPorts(component, shownLayout.get(c.source), used.get(c.source), source.gui_meta?.output_order).map((p) => p.key);
        const given = results.get(c.source)?.outputs;
        const output = kind ? given?.[0] : given?.find((o) => o.port === c.sourcePort);
        return {
          ...before.get(id),
          id,
          type: "wire" as const,
          source: drawn.source,
          sourceHandle: drawn.sourcePort,
          target: drawn.target,
          targetHandle: drawn.input,
          data: {
            carries,
            reading: output && carries === "data" ? describe(output) : "",
            flowing: byId.get(c.target)!.status === "running",
            old: source.status !== "completed" || old.has(source.id),
            lane: Math.max(0, shown.indexOf(drawn.sourcePort)),
            marker: marker
              ? {
                  label: marker.label,
                  from: marker.from,
                  to: nodeTitle(byId.get(drawn.target)!),
                  group: marked.filter((m) => m.source === c.source && m.sourcePort === c.sourcePort).map(idOf),
                }
              : undefined,
          },
        };
      });
    });
  }, [components, nodes, published, results, savedKinds, setCards, setWires, store.run, props.alerting, words]);

  return (
    <MarkerActions value={markerActions}>
    <ReactFlow
      className={selecting ? "canvas selecting" : "canvas"}
      selectionOnDrag={selecting}
      ariaLabelConfig={{ "controls.ariaLabel": msg.canvas.controls, "controls.zoomIn.ariaLabel": msg.canvas.zoomIn, "controls.zoomOut.ariaLabel": msg.canvas.zoomOut }}
      panOnDrag={selecting ? [1] : true} // the middle button still moves it
      nodes={cards}
      edges={wires}
      nodeTypes={nodeTypes}
      edgeTypes={edgeTypes}
      onNodesChange={onCardsChange}
      onEdgesChange={onWiresChange}
      onMoveStart={(event) => { if (event) manual(); }}
      onNodeDragStart={manual}
      onSelectionStart={() => (boxing.current = true)}
      onSelectionEnd={() => {
        boxing.current = false;
        onSelect(flow.getNodes().filter((n) => n.selected).map((n) => n.id));
      }}
      onSelectionChange={({ nodes: chosen }) => {
        if (!boxing.current) onSelect(chosen.map((n) => n.id));
      }}
      onNodeDragStop={(_event, _node, moved) =>
        moved.forEach((m) => patch(m.id, { location_x: Math.round(m.position.x), location_y: Math.round(m.position.y) }))
      }
      isValidConnection={(c) => !whyNot(nodes, components, toConnection(c), savedKinds)}
      onConnectEnd={(_event, { isValid, fromHandle, toHandle }) => {
        // Dropped on a port that does not take it: say why, rather than only refusing.
        if (isValid || !fromHandle || !toHandle || fromHandle.type === toHandle.type) return;
        const [from, to] = fromHandle.type === "source" ? [fromHandle, toHandle] : [toHandle, fromHandle];
        const reason = whyNot(
          nodes,
          components,
          toConnection({ source: from.nodeId, sourceHandle: from.id ?? null, target: to.nodeId, targetHandle: to.id ?? null }),
          savedKinds,
        );
        if (reason) toast(reason, { tone: "bad" });
      }}
      onConnect={(c) => connect(toConnection(c))}
      onClickConnectStart={(event, { nodeId, handleId, handleType }) => {
        if (handleType === "target" && nodeId && handleId) pick(event, nodeId, handleId);
      }}
      onBeforeDelete={async ({ nodes: chosen, edges }) => {
        const gone = new Set(chosen.map((n) => n.id));
        // The cables of a deleted node come along, and only matter where they end in another one.
        return store.free([...gone, ...edges.filter((e) => !gone.has(e.target)).map((e) => toConnection(e).target)]);
      }}
      onDelete={({ nodes: chosen, edges }) => {
        const gone = new Set(chosen.map((n) => n.id));
        const cut = edges.filter((e) => !gone.has(e.source) && !gone.has(e.target));
        if (cut.length) disconnect(cut.map(toConnection));
        remove([...gone]);
      }}
      onDragOver={(event: DragEvent) => {
        if (!event.dataTransfer.types.includes(DRAG_TYPE)) return;
        event.preventDefault();
        event.dataTransfer.dropEffect = "copy";
      }}
      onDrop={(event: DragEvent) => {
        const item = event.dataTransfer.getData(DRAG_TYPE);
        if (!item) return;
        event.preventDefault();
        onDropNew(JSON.parse(item), flow.screenToFlowPosition({ x: event.clientX - 100, y: event.clientY - 20 }));
      }}
      deleteKeyCode={["Delete", "Backspace"]}
      elevateEdgesOnSelect={false} // a raised cable would cover the readings
      connectionRadius={28}
      nodeExtent={WHOLE_CANVAS}
      minZoom={Math.min(0.2, overview.zoom)}
      maxZoom={1.6}
      proOptions={{ hideAttribution: false }}
    >
      {theme === "metro" ? (
        <Background variant={BackgroundVariant.Cross} gap={44} size={5} color="var(--grid)" />
      ) : theme === "circuit" ? (
        <Background variant={BackgroundVariant.Lines} gap={28} lineWidth={1} color="var(--grid)" />
      ) : (
        <Background variant={BackgroundVariant.Dots} gap={20} size={1.4} color="var(--grid)" />
      )}
      <CanvasEdge nodes={nodes} />
      {chosen.length === 1 && focus && (
        <Panel position="top-center" className="canvas-turn">
          <TurnButtons direction={directionOf(focus.data.node)} onTurn={(how) => turn([focus.id], how)} />
        </Panel>
      )}
      {width < 760 && height > 400 && !fitting && !chosen.length && cards.length > 1 && (
        <MiniMap position="top-right" style={{ width: 116, height: 76 }} pannable
          nodeColor="var(--accent)" bgColor="var(--surface)" maskColor="color-mix(in srgb, var(--canvas) 65%, transparent)"
          onPointerDown={manual} />
      )}
      <Controls showInteractive={false} showFitView={false} position="bottom-center" orientation="horizontal"
        onZoomIn={manual} onZoomOut={manual}>
        <ControlButton className="mode react-flow__controls-fitview" aria-label={msg.canvas.fitWorkflow} title={msg.canvas.fitWorkflow}
          aria-pressed={fitting} onClick={() => setView("fit")}>
          <svg viewBox="0 0 16 16" aria-hidden="true"><path d="M2 6V2h4m4 0h4v4m0 4v4h-4m-4 0H2v-4M6 6h4v4H6z" /></svg>
        </ControlButton>
        <ControlButton className="mode" aria-label={msg.canvas.zoomToNode} title={msg.canvas.zoomToSelectedOr}
          aria-pressed={view === "edit"} onClick={() => setView("edit")}>
          <svg viewBox="0 0 16 16" aria-hidden="true"><circle cx="6.5" cy="6.5" r="4.5" /><path d="m10 10 4 4M5 6.5h3m-1.5-1.5v3" /></svg>
        </ControlButton>
        <ControlButton className="mode" aria-label={msg.canvas.connectPorts} title={msg.canvas.connectPorts} onClick={() => setConnecting(true)}>
          <svg viewBox="0 0 16 16" aria-hidden="true"><circle cx="3" cy="4" r="2" /><circle cx="13" cy="12" r="2" /><path d="M5 4c6 0 0 8 6 8" /></svg>
        </ControlButton>
        {MODES.map((mode) => (
          <ControlButton
            key={mode.label}
            className="mode"
            aria-label={mode.label}
            aria-pressed={mode.selecting === selecting}
            title={mode.title}
            onClick={() => setSelecting(mode.selecting)}
          >
            <svg viewBox="0 0 16 16" aria-hidden="true">
              {mode.paths.map((d) => (
                <path key={d} d={d} />
              ))}
            </svg>
          </ControlButton>
        ))}
      </Controls>
      {picking && (
        <MarkerPicker
          at={picking.at}
          markers={picking.markers}
          onClose={stopPicking}
          onPick={({ source, sourcePort }) => {
            connect({ source, sourcePort, target: picking.target, input: picking.input }, true);
            stopPicking();
          }}
        />
      )}
    </ReactFlow>
    {connecting && (
      <ConnectPorts cards={cards} nodes={nodes} check={(c) => whyNot(nodes, components, c, savedKinds)}
        connect={connect} close={() => setConnecting(false)} />
    )}
    </MarkerActions>
  );
}
