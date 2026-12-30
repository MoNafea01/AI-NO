import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { renderToStaticMarkup } from "react-dom/server";
import { expect, test } from "vitest";
import { History } from "./History";
import type { WorkflowStore } from "./useWorkflow";

function history(client: QueryClient) {
  return renderToStaticMarkup(
    <QueryClientProvider client={client}>
      <History store={{ pid: "p", wid: "w", running: false } as WorkflowStore} subflow={undefined} inference
        onClose={() => {}} onShowNode={() => {}} />
    </QueryClientProvider>,
  );
}

test("published versions are on show before their list arrives", () => {
  const html = history(new QueryClient());
  expect(html).toContain("Published versions");
  expect(html).toContain("Loading versions…");
});

test("a run says what it measured, or that there was nothing to compute", () => {
  const client = new QueryClient();
  const run = { status: "completed", error: null, seconds: 2, created_at: new Date().toISOString() };
  client.setQueryData(["runs", "w", undefined], [
    { ...run, id: "a", to_run: 3, scores: [{ node: "Score", name: "val_accuracy", value: 0.96666666 }] },
    { ...run, id: "b", to_run: 0, scores: [] },
    { ...run, id: "c" }, // an older run has neither
  ]);
  client.setQueryData(["snapshots", "w"], [
    { id: "s", version: 1, label: "First", node_count: 2, is_current: false, last_used_at: run.created_at },
  ]);
  const html = history(client);
  expect(html).toContain("Score: val accuracy 0.9667");
  expect(html.match(/No new computation/g)).toHaveLength(1);
  expect(html).toContain("More actions for First");
});
