import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { renderToStaticMarkup } from "react-dom/server";
import { MemoryRouter } from "react-router";
import { expect, test, vi } from "vitest";
import type { ApiNode, Run } from "../api";
import { canvasView, keptInSight } from "./Canvas";
import { needsFirstNode, RunState } from "./Editor";
import { ProblemsPopup } from "./Problems";
import { missingOutputs } from "./Publish";
import type { WorkflowStore } from "./useWorkflow";
import { WorkflowTabs } from "./WorkflowTabs";

vi.mock("../App", () => ({ useAccount: () => ({ isLocal: false }) }));

function node(name: string): ApiNode {
  return { id: name, node_name: name, gui_meta: { displayed_name: name.toUpperCase() } } as ApiNode;
}

test("only unconnected ends need a first step", () => {
  const ends = [node("inference_request"), node("inference_response")];
  expect(needsFirstNode("inference", ends)).toBe(true);
  expect(needsFirstNode("inference", [...ends, node("inference_trained")])).toBe(false);
  expect(needsFirstNode("project", [])).toBe(false);
  const output = node("subflow_output");
  expect(needsFirstNode("subflow", [node("subflow_input"), output])).toBe(true);
  output.in_ports = { Value: "input:result" };
  expect(needsFirstNode("subflow", [node("subflow_input"), output])).toBe(false);
});

test("publish links only to unconnected outputs of this subflow", () => {
  const output = node("subflow_output");
  expect(missingOutputs([
    node("subflow_input"), { ...output, parent_id: "frame" }, output,
    { ...output, in_ports: { Value: "a:result" } },
  ])).toEqual([output]);
});

test("six workflows are all in the strip, and the plus comes right after the last", () => {
  const workflows = Array.from({ length: 6 }, (_, i) => ({ id: String(i), project_id: "p", name: "Flow " + i }));
  const html = renderToStaticMarkup(
    <QueryClientProvider client={new QueryClient()}>
      <MemoryRouter>
        <WorkflowTabs workflow={workflows[5]!} workflows={workflows} />
      </MemoryRouter>
    </QueryClientProvider>,
  );
  for (const w of workflows) {
    expect(html).toContain(`href="/projects/p/${w.id}"`);
  }
  expect(html).toMatch(/<a [^>]*aria-current="page"[^>]*>Flow 5/);
  expect(html).not.toContain("<select");
  expect(html.lastIndexOf("new-workflow")).toBeGreaterThan(html.lastIndexOf("Flow 5"));
});

test("the live status names the running step without listing the queue", () => {
  const nodes = [node("training"), node("waiting")];
  const run = { status: "running", steps: [
    { node_id: "waiting", status: "pending" }, { node_id: "training", status: "running" },
  ] };
  const html = renderToStaticMarkup(<RunState store={{ nodes, run } as WorkflowStore} />);
  expect(html).toContain('role="status"');
  expect(html).toContain("Running TRAINING");
  expect(html).not.toContain("WAITING");
});

test("each failure has a link and the selected card fits above the collapsed alert", () => {
  const nodes = ["a", "b", "c", "d"].map(node);
  const run = { steps: nodes.map((n) => ({ node_id: n.id, status: "failed", error: "Missing data" })) } as Run;
  const html = renderToStaticMarkup(<ProblemsPopup nodes={nodes} run={run} onShow={vi.fn()} onClose={vi.fn()} />);
  expect(html.match(/Show it on the canvas/g)).toHaveLength(4);
  const card = Object.freeze({ x: 1500, y: 2000, width: 220, height: 128 });
  const height = 340 - 44;
  const view = canvasView(card, 390, height, true);
  expect(view.y + (card.y + card.height / 2) * view.zoom).toBe(height / 2);
  expect(view.y + (card.y + card.height) * view.zoom).toBeLessThan(height - 56);
});

test("a panel moves the view only as far as keeps the node in sight", () => {
  const card = { x: 100, y: 100, width: 200, height: 100 };
  const view = { x: 0, y: 0, zoom: 1 };
  expect(keptInSight(card, view, 390, 340)).toBeNull();
  expect(keptInSight(card, view, 300, 180)).toEqual({ x: -24, y: -44, zoom: 1 });
});
