import {
  Background,
  BackgroundVariant,
  type Connection as FlowConnection,
  Controls,
  type Edge,
  ReactFlow,
  useEdgesState,
  useNodesState,
  useReactFlow,
} from "@xyflow/react";
import { type DragEvent, useCallback, useEffect, useMemo, useState } from "react";
import type { Component } from "../api";
import {
  canConnect, type Connection, connections, describe, findOutput, inputPorts, missingInputs, outdated,
  outputAt, outputPorts,
} from "../graph";
import { DRAG_TYPE } from "./dnd";
import { type CardNode, NodeCard } from "./NodeCard";
import type { NewNode } from "./Palette";
import type { WorkflowStore } from "./useWorkflow";
import { Wire, type WireEdge } from "./Wire";

const nodeTypes = { card: NodeCard };
const edgeTypes = { wire: Wire };

const toConnection = (c: FlowConnection | Edge): Connection => ({
  source: c.source,
  sourcePort: c.sourceHandle ?? "0:0",
  target: c.target,
  input: c.targetHandle ?? "",
});

export function Canvas(props: {
  store: WorkflowStore;
  components: Map<string, Component>;
  onSelect: (id: string | null) => void;
  onDropNew: (item: NewNode, at: { x: number; y: number }) => void;
}) {
  const { store, components, onSelect, onDropNew } = props;
  const { connect, disconnect, patch, remove, results } = store;
  const nodes = useMemo(() => store.nodes ?? [], [store.nodes]);
  const flow = useReactFlow();
  const [expanded, setExpanded] = useState<ReadonlySet<string>>(new Set());
  const [cards, setCards, onCardsChange] = useNodesState<CardNode>([]);
  const [wires, setWires, onWiresChange] = useEdgesState<WireEdge>([]);

  const onMore = useCallback((id: string) => setExpanded((all) => new Set(all).add(id)), []);

  useEffect(() => {
    const links = connections(nodes);
    const old = outdated(nodes);
    setCards((previous) => {
      const before = new Map(previous.map((c) => [c.id, c]));
      return nodes.map((node) => {
        const component = components.get(node.node_name);
        const all = outputPorts(component);
        const used = new Set(links.filter((c) => c.source === node.id).map((c) => c.sourcePort));
        const outputs = all.filter((p) => !p.extra || used.has(p.ref) || expanded.has(node.id));
        for (const ref of used) {
          const port = !outputs.some((p) => p.ref === ref) && findOutput(component, ref);
          if (port) outputs.push(port);
        }
        const known = before.get(node.id);
        const saved = { x: node.gui_meta?.location_x ?? 0, y: node.gui_meta?.location_y ?? 0 };
        const kind = component?.displayed_name || node.node_name;
        const name = node.gui_meta?.displayed_name;
        return {
          ...known,
          id: node.id,
          type: "card" as const,
          position: known?.dragging ? known.position : saved,
          data: {
            node,
            title: !name || name === node.node_name ? kind : name,
            kind,
            inputs: inputPorts(component),
            outputs,
            hidden: all.filter((p) => p.extra).length && !expanded.has(node.id) ? all.length - outputs.length : 0,
            result: results.get(node.id),
            missing: missingInputs(node, component),
            outdated: old.has(node.id),
            onMore,
          },
        };
      });
    });
    setWires((previous) => {
      const before = new Map(previous.map((w) => [w.id, w]));
      const byId = new Map(nodes.map((n) => [n.id, n]));
      return links.map((c) => {
        const id = `${c.target}:${c.input}`;
        const source = byId.get(c.source)!;
        const component = components.get(source.node_name);
        const carries = findOutput(component, c.sourcePort)?.carries ?? "data";
        const output = outputAt(results.get(c.source), component, c.sourcePort);
        return {
          ...before.get(id),
          id,
          type: "wire" as const,
          source: c.source,
          sourceHandle: c.sourcePort,
          target: c.target,
          targetHandle: c.input,
          data: {
            carries,
            reading: output && carries === "data" ? describe(output) : "",
            flowing: byId.get(c.target)!.status === "running",
            old: source.status !== "completed" || old.has(source.id),
          },
        };
      });
    });
  }, [components, expanded, nodes, onMore, results, setCards, setWires]);

  return (
    <ReactFlow
      className="canvas"
      nodes={cards}
      edges={wires}
      nodeTypes={nodeTypes}
      edgeTypes={edgeTypes}
      onNodesChange={onCardsChange}
      onEdgesChange={onWiresChange}
      onSelectionChange={({ nodes: chosen }) => onSelect(chosen.length === 1 ? chosen[0]!.id : null)}
      onNodeDragStop={(_event, _node, moved) =>
        moved.forEach((m) => patch(m.id, { location_x: Math.round(m.position.x), location_y: Math.round(m.position.y) }))
      }
      isValidConnection={(c) => canConnect(nodes, components, toConnection(c))}
      onConnect={(c) => connect(toConnection(c))}
      onDelete={({ nodes: chosen, edges }) => {
        const gone = new Set(chosen.map((n) => n.id));
        const cut = edges.filter((e) => !gone.has(e.source) && !gone.has(e.target));
        if (cut.length) disconnect(cut.map(toConnection));
        remove([...gone]);
      }}
      onDragOver={(event: DragEvent) => {
        if (event.dataTransfer.types.includes(DRAG_TYPE)) event.preventDefault();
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
      minZoom={0.2}
      maxZoom={1.6}
      fitView
      fitViewOptions={{ maxZoom: 1, padding: "48px" }}
      proOptions={{ hideAttribution: false }}
    >
      <Background variant={BackgroundVariant.Dots} gap={20} size={1.4} color="var(--dots)" />
      <Controls showInteractive={false} position="bottom-right" />
    </ReactFlow>
  );
}
