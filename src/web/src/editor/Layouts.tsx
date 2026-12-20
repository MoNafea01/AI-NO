import type { ApiNode, Component } from "../api";
import { connections, inputLayout, layouts, outputLayout } from "../graph";
import { Section } from "./Section";
import type { WorkflowStore } from "./useWorkflow";

/** Picks which set of input and output ports a node shows. Nothing is drawn for a node with only one of each. */
export function Layouts({ node, component, store }: { node: ApiNode; component?: Component; store: WorkflowStore }) {
  const used = connections(store.nodes ?? []).filter((c) => c.source === node.id).map((c) => c.sourcePort);
  const sides = (
    [
      ["inputs", "Input ports", inputLayout(node, component)],
      ["outputs", "Output ports", outputLayout(node, component, used)],
    ] as const
  )
    .map(([side, label, value]) => ({ side, label, value, all: layouts(component, side) }))
    .filter(({ all }) => all.length > 1);
  if (!sides.length) return null;
  return (
    <Section title="Ports" note={sides.map(({ all, value }) => all[value]?.name).join(", ")}>
      {sides.map(({ side, label, value, all }) => (
        <label className="field" key={side}>
          {label}
          <select value={value} onChange={(e) => store.setLayout(node.id, component, side, Number(e.target.value))}>
            {all.map((group, i) => (
              <option key={group.name} value={i}>
                {group.name}
              </option>
            ))}
          </select>
        </label>
      ))}
    </Section>
  );
}
