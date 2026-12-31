import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { api } from "../api";
import { runShortcut } from "./Editor";
import { OutputView } from "./Inspector";
import { useWorkflow, type WorkflowStore } from "./useWorkflow";

vi.mock("../App", () => ({ useAccount: () => ({ isLocal: false }) }));

const querySelector = vi.fn();
const enter = { key: "Enter", ctrlKey: true } as KeyboardEvent;

beforeEach(() => {
  vi.stubGlobal("sessionStorage", { getItem: () => null, setItem: vi.fn(), removeItem: vi.fn() });
  vi.stubGlobal("document", { querySelector: querySelector.mockReset() });
  vi.spyOn(api, "run").mockRejectedValue(new Error("Stop after the request"));
});

afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

function workflow(client = new QueryClient()) {
  if (!client.getQueryData(["nodes", "w"])) {
    client.setQueryData(["nodes", "w"], [{ id: "n", node_name: "evaluator", status: "completed" }]);
  }
  let store!: WorkflowStore;
  function EditorState() {
    store = useWorkflow("p", "w", "here");
    return null;
  }
  renderToStaticMarkup(<QueryClientProvider client={client}><EditorState /></QueryClientProvider>);
  return store;
}

test.each(["Run", "Ctrl+Enter", "Run from here"])("%s never runs a refused edit", async (action) => {
  const store = workflow();
  vi.spyOn(api, "updateNodes").mockRejectedValue(new Error("Refused"));
  store.patch("n", { params: { metric: "precision" } });
  if (action === "Ctrl+Enter") expect(runShortcut(enter)).toBe(true);
  await store.start(action === "Run from here" ? ["n"] : []);
  expect(api.updateNodes).toHaveBeenCalledOnce();
  expect(api.run).not.toHaveBeenCalled();
  expect(await store.ready()).toBe(false);
});

test("returning to a cached tab keeps its refused edits and recovery action", async () => {
  const client = new QueryClient();
  const store = workflow(client);
  vi.spyOn(api, "updateNodes").mockRejectedValue(new Error("Offline"));
  store.patch("n", { displayed_name: "Edited" });
  await store.settled();
  const reopened = workflow(client);
  expect(reopened.saveState).toBe("failed");
  expect(reopened.saveError).toBe("Offline");
  await reopened.start();
  expect(api.run).not.toHaveBeenCalled();
});

test("retry preserves the order of edits made after a refusal", async () => {
  const store = workflow();
  const save = vi.spyOn(api, "updateNodes").mockRejectedValueOnce(new Error("Offline")).mockResolvedValue({ updated: ["n"] });
  store.patch("n", { displayed_name: "First" });
  await store.settled();
  store.patch("n", { displayed_name: "Second" });
  await store.retry();
  expect(save.mock.calls.map(([, edits]) => edits[0]?.displayed_name)).toEqual(["First", "First", "Second"]);
  await store.start();
  expect(api.run).toHaveBeenCalledOnce();
});

test("only a successful reload clears a missing node refusal", async () => {
  const store = workflow();
  vi.spyOn(api, "updateNodes").mockResolvedValue({ updated: [] });
  vi.spyOn(api, "nodes").mockRejectedValueOnce(new Error("Offline")).mockResolvedValue([]);
  store.patch("n", { displayed_name: "Edited" });
  await expect(store.discard()).rejects.toThrow("Offline");
  expect(await store.ready()).toBe(false);
  await store.discard();
  expect(await store.ready()).toBe(true);
});

test("invalid parameters get focus instead of running", async () => {
  const store = workflow();
  const focus = vi.fn();
  querySelector.mockReturnValue({ focus });
  await store.start();
  expect(focus).toHaveBeenCalledOnce();
  expect(api.run).not.toHaveBeenCalled();
});

test("the run shortcut leaves dialogs and editable fields alone", () => {
  querySelector.mockReturnValueOnce({});
  expect(runShortcut(enter)).toBe(false);
  const target = { closest: () => ({}) } as unknown as HTMLElement;
  expect(runShortcut({ ...enter, target })).toBe(false);
  expect(runShortcut({ ...enter, ctrlKey: false, metaKey: true })).toBe(true);
});

test("only scores that represent proportions are percentages", () => {
  const score = (metric: string) => renderToStaticMarkup(
    <OutputView name="Evaluation results" metric={metric} output={{ port: "evaluation_results", kind: "scalar", value: 1 }} />,
  );
  expect(score("accuracy")).toContain("Accuracy");
  expect(score("accuracy")).toContain("100%");
  expect(score("r2")).toContain("R²");
  expect(score("r2")).not.toContain("%");
});
