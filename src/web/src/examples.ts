import { msg } from "./i18n";
import { api, type Component, type Params } from "./api";

export type ExampleName = "iris" | "fashion" | "garbage";
export const EXAMPLES: { name: ExampleName; title: string; about: string }[] = [
  {
    name: "iris",
    get title() { return msg.examples.irisFlowers; },
    get about() { return msg.examples.splitTheDataScale; },
  },
  {
    name: "fashion",
    get title() { return msg.examples.fashionMnist; },
    get about() { return msg.examples.recogniseClothesInSmall; },
  },
  {
    name: "garbage",
    get title() { return msg.examples.garbageClassification; },
    get about() { return msg.examples.recogniseYourImagesIn; },
  },
];

interface DesignNode {
  id: string;
  node_name: string;
  workflow_id: string;
  params: Params;
  in_ports: Record<string, string>;
  gui_meta: Record<string, unknown>;
}
/** A project as the server imports it. */
export interface Design {
  format_version: number;
  kind: "project";
  name: string;
  description: string;
  workflows: { id: string; name: string }[];
  nodes: DesignNode[];
}
type Inputs = Record<string, string>;

/** Draws the nodes of one workflow; an input is the `"node:output"` it is connected to. */
class Drawing {
  readonly id = crypto.randomUUID();
  constructor(
    readonly name: string,
    private readonly components: Component[],
    readonly nodes: DesignNode[],
  ) {}

  add(
    node_name: string,
    displayed_name: string,
    [column, row]: [number, number],
    in_ports: Inputs = {},
    params: Params = {},
    direction: "left" | "right" = "right",
  ): string {
    const component = this.components.find((c) => c.name === node_name);
    if (!component) throw new Error(msg.examples.thisVersionOfAi(node_name));
    const defaults = Object.fromEntries((component.params ?? []).map((p) => [p.name, p.default ?? null]));
    const id = crypto.randomUUID();
    const gui_meta = { displayed_name, location_x: column * 270, location_y: row * 200, direction };
    this.nodes.push({ id, node_name, workflow_id: this.id, params: { ...defaults, ...params }, in_ports, gui_meta });
    return id;
  }
}

function project(name: string, description: string, components: Component[], workflows: Record<string, (d: Drawing) => void>): Design {
  const nodes: DesignNode[] = [];
  const drawings = Object.entries(workflows).map(([title, draw]) => {
    const drawing = new Drawing(title, components, nodes);
    draw(drawing);
    return { id: drawing.id, name: title };
  });
  return { format_version: 4, kind: "project", name, description, workflows: drawings, nodes };
}

// ── Iris ──

export const irisDesign = (components: Component[]) =>
  project(msg.examples.irisClassifier, msg.examples.exampleRecogniseIrisSpecies, components, {
    Classify: (d) => {
      const data = d.add("data_loader", msg.examples.irisFlowers, [0, 0.5], {}, { dataset_name: "iris" });
      const split = d.add("train_test_splitter", msg.examples.trainAndTest, [1.2, 0.5], { X: `${data}:X`, y: `${data}:y` }, { test_size: 0.3, random_state: 42 });
      const scaler = d.add("standard_scaler", msg.examples.standardScaler, [1.2, 1.9]);
      // Learns from the training rows only, so the test rows stay unseen.
      const train = d.add("fit_transform_preprocessor", msg.examples.fitAndScaleTraining, [2.4, 1.3], {
        "Fitted Preprocessor": `${scaler}:preprocessor`,
        Data: `${split}:x_train`,
      });
      const test = d.add("preprocessor_transformer", msg.examples.scaleTestRows, [3.6, 1.9], {
        "Fitted Preprocessor": `${train}:fitted_preprocessor`,
        Data: `${split}:x_test`,
      });
      const model = d.add("logistic_regression", msg.examples.logisticRegression, [3.6, -0.7], {}, { max_iter: 500 });
      const fitted = d.add("model_fitter", msg.examples.train, [4.8, -0.4], {
        Model: `${model}:model`,
        X: `${train}:transformed_data`,
        y: `${split}:y_train`,
      });
      d.add("predictor", msg.examples.predictTestRows, [6, 2.4], { "Fitted Model": `${fitted}:fitted_model`, X: `${test}:transformed_data` });
      score(d, fitted, `${test}:transformed_data`, split, [6, 0.4]);
    },
  });

function score(d: Drawing, fitted: string, X: string, split: string, [column, row]: [number, number], of = "") {
  const inputs = { Model: `${fitted}:fitted_model`, X, y: `${split}:y_test` };
  d.add("evaluator", of ? msg.examples.accuracyOf(of) : msg.examples.accuracy, [column, row], inputs, { metric: "accuracy" });
  d.add("evaluator", of ? msg.examples.f1ScoreOf(of) : msg.examples.f1Score, [column, row + 1], inputs, { metric: "f1" });
}

type Layers = [node_name: string, title: string, params: Params][];

/** Connects layers one after the other; returns the last. They go back and forth like a snake, so cables stay short. */
function chain(d: Drawing, layers: Layers, perRow: number): string {
  let previous = "";
  layers.forEach(([name, title, params], i) => {
    const row = Math.floor(i / perRow);
    const back = row % 2 === 1;
    const column = back ? perRow - 1 - (i % perRow) : i % perRow;
    previous = d.add(name, title, [column, row], previous ? { layer: `${previous}:layer` } : {}, params, back ? "left" : "right");
  });
  return previous;
}

const LEARNING = { optimizer: "adam", loss: "sparse_categorical_crossentropy" };

// ── Fashion-MNIST ──

export const fashionDesign = (components: Component[]) =>
  project(msg.examples.fashionMnist, msg.examples.exampleRecogniseTenKinds, components, {
    Compare: (d) => {
      const relu = { activation: "relu" };
      const layers: Layers = [
        ["input_layer", msg.examples.photo2828, { shape: [28, 28, 1] }],
        ["conv2d_layer", msg.examples.conv1, { filters: 32, ...relu }],
        ["maxpool2d_layer", msg.examples.pool1, {}],
        ["conv2d_layer", msg.examples.conv2, { filters: 64, ...relu }],
        ["maxpool2d_layer", msg.examples.pool2, {}],
        ["flatten_layer", msg.examples.flatten, {}],
        ["dense_layer", msg.examples.dense128, { units: 128, ...relu }],
        ["dropout_layer", msg.examples.dropout, { rate: 0.3 }],
        ["dense_layer", msg.examples.n10Classes, { units: 10, activation: "softmax" }],
        ["sequential_model", msg.examples.network, {}],
      ];
      const compiled = d.add("model_compiler", msg.examples.compile, [1, 2.2], { model: `${chain(d, layers, 5)}:model` }, LEARNING);
      const data = d.add("data_loader", msg.examples.clothes, [0, 3.6], {}, { dataset_name: "fashion_mnist" });
      const split = d.add("train_test_splitter", msg.examples.trainAndTest, [1, 3.6], { X: `${data}:X`, y: `${data}:y` }, { test_size: 0.2, random_state: 42 });
      const trained = d.add(
        "nn_fitter",
        msg.examples.trainTheNetwork,
        [2, 2.6],
        { model: `${compiled}:compiled_model`, X: `${split}:x_train`, y: `${split}:y_train` },
        { epochs: 10, batch_size: 32, validation_split: 0.1 },
      );
      score(d, trained, `${split}:x_test`, split, [3, 2.2], msg.examples.theNetwork);
      score(d, svc(d, `${split}:x_train`, split, [1, 5], [2, 4.6]), `${split}:x_test`, split, [3, 4.4], msg.examples.theSvc);
    },
  });

// ── Garbage ──

export const IMAGES = "garbage_images.zip";
const SIZE = 128;
const SVC_SIZE = 64; // it compares every pixel with every image, so small ones save minutes

/** The images, split into training and test rows; returns the splitter. */
function images(d: Drawing, row: number, image_size = SIZE) {
  const data = d.add("data_loader", msg.examples.images, [0, row], {}, { dataset_path: IMAGES, image_size, images_per_class: 200 });
  return d.add("train_test_splitter", msg.examples.trainAndTest, [1, row], { X: `${data}:X`, y: `${data}:y` }, { test_size: 0.2, random_state: 42 });
}

/** A small convolutional network; returns the node that trains it. */
function network(d: Drawing, split: string, classes: number) {
  const relu = { activation: "relu" };
  const layers: Layers = [["input_layer", msg.examples.image2(SIZE, SIZE), { shape: [SIZE, SIZE, 3] }]];
  [32, 64, 128, 128].forEach((filters, i) =>
    layers.push(
      ["conv2d_layer", msg.examples.conv(i + 1), { filters, ...relu }],
      ["batchnorm_layer", msg.examples.normalize(i + 1), {}],
      ["maxpool2d_layer", msg.examples.pool(i + 1), {}],
    ),
  );
  layers.push(
    ["flatten_layer", msg.examples.flatten, {}],
    ["dropout_layer", msg.examples.dropout, { rate: 0.3 }],
    ["dense_layer", msg.examples.dense128, { units: 128, ...relu }],
    ["batchnorm_layer", msg.examples.normalize5, {}],
    ["dropout_layer", msg.examples.dropout2, { rate: 0.3 }],
    ["dense_layer", msg.examples.classes, { units: classes, activation: "softmax" }],
    ["sequential_model", msg.examples.network, {}],
  );
  const compiled = d.add("model_compiler", msg.examples.compile, [7, 2], { model: `${chain(d, layers, 7)}:model` }, LEARNING);
  return d.add(
    "nn_fitter",
    msg.examples.trainTheNetwork,
    [2, 3.6],
    { model: `${compiled}:compiled_model`, X: `${split}:x_train`, y: `${split}:y_train` },
    { epochs: 8, batch_size: 32, validation_split: 0.1 },
  );
}

/** A support vector classifier; returns the node that trains it. */
function svc(d: Drawing, X: string, split: string, model: [number, number], fitter: [number, number]) {
  const made = d.add("svc", "SVC", model, {}, { kernel: "rbf", C: 1.0 });
  return d.add("model_fitter", msg.examples.trainTheSvc, fitter, { Model: `${made}:model`, X, y: `${split}:y_train` });
}

export const garbageDesign = (components: Component[], classes: number) =>
  project(msg.examples.garbageClassification, msg.examples.exampleOneSetOf, components, {
    "1. Neural network": (d) => {
      const split = images(d, 3.6);
      score(d, network(d, split, classes), `${split}:x_test`, split, [3, 3.6]);
    },
    "2. SVC": (d) => {
      const split = images(d, 0, SVC_SIZE);
      score(d, svc(d, `${split}:x_train`, split, [1, 1.2], [2, 0]), `${split}:x_test`, split, [3, 0]);
    },
    "3. Hybrid": (d) => {
      const split = images(d, 3.6);
      const fitted = network(d, split, classes);
      const features = (title: string, part: string, row: number) =>
        d.add("feature_extractor", title, [3, row], { "Fitted Model": `${fitted}:fitted_model`, X: `${split}:${part}` }, { layer: "last_hidden" });
      const train = features(msg.examples.trainingFeatures, "x_train", 3.6);
      const test = features(msg.examples.testFeatures, "x_test", 4.8);
      score(d, svc(d, `${train}:features`, split, [3, 6], [4, 3.6]), `${test}:features`, split, [5, 3.6]);
    },
  });

/** How many folders of images a zip file has, as the data loader counts them. Reads only its list of files. */
export async function countClasses(file: Blob): Promise<number> {
  const unreadable = new Error(msg.examples.thisZipFileCant);
  const tail = new DataView(await file.slice(-(22 + 0xffff)).arrayBuffer());
  let end = tail.byteLength - 22;
  while (end >= 0 && tail.getUint32(end, true) !== 0x06054b50) end--;
  if (end < 0) throw unreadable;
  const size = tail.getUint32(end + 12, true);
  const start = tail.getUint32(end + 16, true);
  const list = new DataView(await file.slice(start, start + size).arrayBuffer());
  const classes = new Set<string>();
  for (let at = 0; at + 46 <= list.byteLength; ) {
    if (list.getUint32(at, true) !== 0x02014b50) throw unreadable;
    const length = list.getUint16(at + 28, true);
    const name = new TextDecoder().decode(new Uint8Array(list.buffer, at + 46, length));
    const folders = name.replaceAll("\\", "/").split("/");
    const image = folders.pop()!;
    if (folders.length && !image.startsWith(".") && !folders.includes("__MACOSX") && /\.(jpe?g|png|bmp|gif|webp)$/i.test(image)) {
      classes.add(folders.at(-1)!);
    }
    at += 46 + length + list.getUint16(at + 30, true) + list.getUint16(at + 32, true);
  }
  if (classes.size < 2) throw new Error(msg.examples.thisZipFileNeeds);
  return classes.size;
}

/** Makes the example's project; returns its id. */
export async function createExample(name: ExampleName, components: Component[], file: File | null): Promise<string> {
  if (name === "iris") return add(irisDesign(components));
  if (name === "fashion") return add(fashionDesign(components));
  if (!file) throw new Error(msg.examples.chooseAZipFile);
  const id = await add(garbageDesign(components, await countClasses(file)));
  try {
    await api.uploadFile(id, new File([file], IMAGES), false);
  } catch (e) {
    await api.deleteProject(id).catch(() => {}); // it can't run without its images
    throw e;
  }
  return id;
}
const add = async (design: Design) => (await api.importProject(design, design.name)).project_id;
