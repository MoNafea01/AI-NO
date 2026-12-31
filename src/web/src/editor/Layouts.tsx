import { msg } from "../i18n";
import type { ApiNode, Component } from "../api";
import { connections, inputLayout, inputPorts, isInferenceEnd, isSubflowPort, layouts, newOrder, outputLayout, outputPorts } from "../graph";
import { PortOrder } from "./PortOrder";
import { Section } from "./Section";
import type { WorkflowStore } from "./useWorkflow";

/** Picks which set of input and output ports a node shows, and in what order. Not drawn if there is nothing to pick. */
export function Layouts({ node, component, store }: { node: ApiNode; component?: Component; store: WorkflowStore }) {
  if (isSubflowPort(node) || isInferenceEnd(node)) return null;
  const used = connections(store.nodes ?? []).filter((c) => c.source === node.id).map((c) => c.sourcePort);
  const { input_order = [], output_order = [] } = node.gui_meta ?? {};
  const inLayout = inputLayout(node, component);
  const outLayout = outputLayout(node, component, used);
  const sides = [
    {
      side: "inputs" as const,
      label: msg.layouts.inputPorts,
      value: inLayout,
      ports: inputPorts(component, inLayout, Object.keys(node.in_ports ?? {}), input_order),
      order: input_order,
      save: (order: string[]) => store.patch(node.id, { input_order: order }),
    },
    {
      side: "outputs" as const,
      label: msg.layouts.outputPorts,
      value: outLayout,
      ports: outputPorts(component, outLayout, used, output_order),
      order: output_order,
      save: (order: string[]) => store.patch(node.id, { output_order: order }),
    },
  ]
    .map((s) => ({ ...s, all: layouts(component, s.side) }))
    .filter(({ all, ports }) => all.length > 1 || ports.length > 1);
  if (!sides.length) return null;
  const note = sides.filter(({ all }) => all.length > 1).map(({ all, value }) => all[value]?.name).join(", ");
  return (
    <Section title={msg.layouts.ports} note={note}>
      {sides.map(({ side, label, value, all, ports, order, save }) => (
        <div className="port-side" key={side}>
          {all.length > 1 ? (
            <label className="field">
              {label}
              <select value={value} disabled={store.locked.has(node.id)} onChange={(e) => store.setLayout(node.id, component, side, Number(e.target.value))}>
                {all.map((group, i) => (
                  <option key={group.name} value={i}>
                    {group.name}
                  </option>
                ))}
              </select>
            </label>
          ) : (
            <h4>{label}</h4>
          )}
          {ports.length > 1 && (
            <PortOrder label={label} ports={ports} onChange={(keys) => save(newOrder(keys, order))} />
          )}
          {ports.length > 1 && order.length > 0 && (
            <button type="button" className="link" onClick={() => save([])}>
              {msg.layouts.resetOrder}
            </button>
          )}
        </div>
      ))}
    </Section>
  );
}
