import { api, type Params } from "./api";

/** A complete first workflow, so that a new user can press Run straight away. */
export async function createExample(): Promise<{ pid: string; wid: string }> {
  const project = await api.createProject("Iris classifier", "Example: recognise iris species");
  const workflow = await api.createWorkflow(project.id, "Classify");
  const add = async (
    node_name: string,
    displayed_name: string,
    [location_x, location_y]: [number, number],
    in_ports: Record<string, string> = {},
    params: Params = {},
  ) => {
    const node = { node_name, displayed_name, location_x, location_y, in_ports, params };
    return (await api.createNode(project.id, workflow.id, node)).id;
  };
  const data = await add("data_loader", "Iris flowers", [0, 40], {}, { dataset_name: "iris" });
  const split = await add(
    "train_test_splitter",
    "Split",
    [320, 40],
    { X: `${data}:X`, y: `${data}:y` },
    { test_size: 0.3, random_state: 42 },
  );
  const model = await add("logistic_regression", "Logistic regression", [320, 330], {}, { max_iter: 500 });
  const fit = await add("model_fitter", "Train", [660, 300], {
    Model: `${model}:model`,
    X: `${split}:x_train`,
    y: `${split}:y_train`,
  });
  await add(
    "evaluator",
    "Accuracy",
    [1000, 40],
    { Model: `${fit}:fitted_model`, X: `${split}:x_test`, y: `${split}:y_test` },
    { metric: "accuracy" },
  );
  return { pid: project.id, wid: workflow.id };
}
