/** Everything the UI knows about the HTTP API. */

export type Ports = Record<string, string>;
export type Params = Record<string, unknown>;
export type NodeStatus = "pending" | "running" | "completed" | "failed" | "skipped" | "cancelled";

/** The side of a node its outputs are on. The inputs are always opposite. */
export type Direction = "right" | "down" | "left" | "up";

import { msg } from "./i18n";
import type { Cell, Column } from "./graph";

export interface Project {
  id: string;
  /** A subflow and an inference flow are projects of their own kind, so the same editor opens them. */
  kind: "project" | "subflow" | "inference";
  name: string;
  description: string | null;
  created_at: string | null;
}

/** A saved result that an inference flow can use. */
export interface Trained {
  /** Null if it is only left in a version, which has it at `node`. */
  id: string | null;
  node: string | null;
  saved_at: string;
  /** Those of the flow that asks with it, newest first. */
  versions: number[];
  /** Whether it belongs to that flow. */
  here: boolean;
  name: string;
  node_name: string;
  port_type: "fitted_model" | "fitted_preprocessor";
  /** Null if it is kept for all projects. */
  project: string | null;
  path: string | null;
  used_in: Saved["used_in"];
}

export interface InferenceFlow extends Project {
  /** The number of its latest version; null before it is first published. */
  version: number | null;
  /** Whether its endpoint is on; null if it has none. */
  running: boolean | null;
}
export interface InferenceVersion {
  number: number;
  note: string;
  created_at: string;
  columns: string[];
  takes_image: boolean;
  trained: string[];
  /** With the examples there are now; null without any. */
  score: Score | null;
  /** Why it could not be tried with them. */
  problem: string | null;
  /** It has yet to be tried with some of them. */
  untried: boolean;
  /** How many of them it was trained on; null if that is not known. */
  seen: number | null;
  /** The score without those that any version was trained on, if there are some. */
  unseen: Score | null;
}
/** How a flow does with its examples: `right` of `total`, or `off` by that much on average if it gives numbers. */
export interface Score {
  total: number;
  right?: number;
  off?: number;
}
/** What it answered to one of them. */
export interface Judged {
  said: Cell;
  /** The right class, called as in `said`. Not in what was kept before AI-NO said so. */
  wanted?: string;
  right?: boolean;
  off?: number;
}
export interface Example {
  id: string;
  /** Null for an image. */
  row: Record<string, Cell> | null;
  name: string | null;
  answer: Cell;
}
/** Its image is a small JPEG in base64, or null if it cannot be read. */
export interface SmallImage {
  name: string;
  image: string | null;
}
/** A folder of images, with a few of them. */
export interface ImageClass {
  name: string;
  count: number;
  images: SmallImage[];
}
export interface ImageClasses {
  classes: ImageClass[];
  /** Images that are in no folder. */
  outside: number;
}
/** What is in a column of a file. Without `bars` or `values` there is nothing to draw. */
export interface TableColumn {
  name: string;
  kind: "number" | "text";
  missing: number;
  distinct: number;
  min?: number;
  max?: number;
  mean?: number | null;
  /** How many numbers are in each of the equal parts from `min` to `max`. */
  bars?: number[];
  /** The most frequent ones. */
  values?: { value: string; count: number }[];
}
export interface TableSummary {
  rows: number;
  /** All of them: `columns` has only some of a very wide table. */
  column_count: number;
  missing: number;
  columns: TableColumn[];
  /** The last column is what a model learns to say. */
  has_target: boolean;
}
/** The rows or examples with one right answer, and what was said instead. */
export interface ByAnswer {
  answer: string;
  total: number;
  right: number;
  /** What it was mistaken for, the most often first. */
  instead: [said: string, count: number][];
}
/** What became of the examples that were given. */
export interface Added {
  added: number;
  skipped: number;
  already: number;
  left_out: number;
}
/** What an endpoint did in some time. */
export interface Counts {
  requests: number;
  rows: number;
  failed: number;
  /** Requests by what went wrong: "wrong", "key", "stopped", "unavailable" or "other". */
  errors: Record<string, number>;
  usual_ms: number | null;
  /** 95 % of the answers were faster. */
  slow_ms: number | null;
  /** Rows by the class they got. */
  classes: Record<string, number>;
  /** The mean of the highest probability. */
  sure: number | null;
  /** Of answers that are numbers. */
  mean: number | null;
  least: number | null;
  most: number | null;
}
export type Bar = Counts & { start: string; versions: number[] };
export interface Monitoring {
  /** The hours that a bar stands for. */
  step: number;
  total: Counts;
  /** What the answers were in the training: the part of each class, or the mean. Null if it is not known. */
  trained: { classes: Record<string, number>; mean: number | null } | null;
  versions: (Counts & { number: number })[];
  bars: Bar[];
}
/** What the endpoint answers. */
export interface Predicted {
  predictions: { value: Cell; name?: string | null }[];
  version: number;
}
export interface Tried {
  /** Why they could not be tried. */
  problem: string | null;
  /** The flow as it is now; null without examples. */
  now: Score | null;
  /** How many of them it was trained on; null if that is not known. */
  seen: number | null;
  /** The version in use, or why it could not be tried. */
  before: (Partial<Score> & { number: number; problem?: string; seen?: number | null }) | null;
  /** Without those that one of the two was trained on. Null if there are none, or no others. */
  unseen: { now: Score; before: Score } | null;
  /** By example. */
  answers: Record<string, Judged & { before?: Judged }>;
}
/** Where other programs send their requests to an inference flow. */
export interface Endpoint {
  name: string;
  path: string;
  running: boolean;
  version: number | null;
  state: "stopped" | "loading" | "ready" | "failed";
  problem: string | null;
  /** What that version takes, and a value for each. */
  columns: Column[];
  sample: Cell[];
}

/** Endpoints of this computer that programs elsewhere can ask, through a tunnel. */
export interface PublicAccess {
  /** Null while there is none. The path of an endpoint follows it. */
  address: string | null;
  has_token: boolean;
  /** By flow, until when. */
  flows: Record<string, string>;
}

export interface InferencePublished extends InferenceVersion {
  /** Null on a server, where nothing answers yet. */
  endpoint: Endpoint | null;
  /** Only with the first version, and never shown again. */
  key: string | null;
}
export interface InferenceCopied extends InferencePublished {
  /** Of the new flow. */
  id: string;
}

export interface InferenceCheck {
  next_version: number;
  /** Since the latest version. */
  changed: boolean;
  /** Why it cannot be published. */
  problems: string[];
  /** What is probably wrong. */
  warnings: string[];
  /** Null without examples. */
  tried: Tried | null;
}

/** What an inference flow made from a training workflow would have. */
export interface InferenceDraft {
  /** Names; empty if the data could not be followed back to where it was loaded. */
  columns: string[];
  takes_image: boolean;
  steps: string[];
  trained: string[];
  /** With `open`, the draft has a cable to connect in its place. */
  left_out: { name: string; reason: string; open: boolean }[];
  /** Those made here before, with what was trained that each does not use. */
  flows: { id: string; name: string; missing: string[] }[];
  /** What was trained that has rows of the training data in it; only told before it is sent to the server. */
  keeps_rows: string[];
}

/** A project in the list, with what the nodes of its workflows use. */
export interface ListedProject extends Project {
  models: string[];
  datasets: string[];
}

export interface SubflowPort {
  id: string;
  name: string;
  /** What it takes or gives, like a port of the catalog; "any" if nothing says. */
  type: string;
}
/** A connection that a newer version of a subflow has no place for. */
export interface FuturePorts {
  inputs: { name: string; source: string | null }[];
  /** Nothing uses a last result yet. */
  outputs: { name: string; source: string | null; used_by: string[] }[];
}
export interface CutConnection {
  source: string;
  target: string;
}
export interface SubflowUpdate {
  version: number;
  /** The versions after the one in use, newest first. */
  notes: SubflowVersion[];
  cut: CutConnection[];
  lost: LostParams[];
}
/** Parameters that were changed where a subflow is used, in a node that a newer version does not have. */
export interface LostParams {
  node: string;
  params: string[];
}
/** A place where a subflow is used. */
export interface SubflowUse {
  node_id: string;
  version: number;
  project_id: string;
  project: string;
  workflow_id: string;
  workflow: string;
  running: boolean;
  cut: CutConnection[];
  lost: LostParams[];
}
export interface SubflowVersion {
  number: number;
  note: string;
  inputs: SubflowPort[];
  outputs: SubflowPort[];
  created_at: string;
}
/** What to copy of a subflow; empty for what is drawn now. */
export type SubflowSource = { version?: number; snapshot_id?: string };
export interface Subflow {
  id: string; // also its project's
  name: string;
  description: string | null;
  created_at: string | null;
  /** The latest one; null before it is first published. */
  version: SubflowVersion | null;
}
/** A subflow, and what publishing it as it is now would say. */
export interface SubflowDetails extends Subflow {
  versions: SubflowVersion[];
  /** The number that publishing gives; those of deleted versions are not used again. */
  next_version: number;
  /** Since the latest version. */
  changed: boolean;
  problems: string[];
  untested: string[];
  left_out: string[];
}

export interface Workflow {
  id: string;
  name: string;
  description?: string | null;
  project_id: string;
}

export interface ApiNode {
  id: string;
  node_name: string;
  params: Params | null;
  type: string;
  workflow_id: string | null;
  /** In a subflow that is used here: its "subflow" node, which is the card on the canvas. */
  parent_id?: string | null;
  /** The node of the subflow it is a copy of. */
  origin_id?: string | null;
  gui_meta: {
    displayed_name?: string;
    location_x?: number;
    location_y?: number;
    input_group?: number;
    output_group?: number;
    direction?: Direction;
    /** Keys of its ports as they are shown; those not listed come after. */
    input_order?: string[];
    output_order?: string[];
    /** Inputs whose cable is drawn as a marker at each end. */
    marked_inputs?: string[];
  } | null;
  in_ports: Ports | null;
  status: NodeStatus;
}

export interface NodePatch {
  params?: Params;
  in_ports?: Ports;
  displayed_name?: string;
  location_x?: number;
  location_y?: number;
  // Null goes back to how the editor shows it by itself.
  input_group?: number | null;
  output_group?: number | null;
  direction?: Direction | null;
  input_order?: string[] | null;
  output_order?: string[] | null;
  marked_inputs?: string[] | null;
}

export interface Output {
  port: string;
  item?: number;
  kind: "array" | "scalar" | "model" | "network" | "object" | "none";
  shape?: number[];
  columns?: unknown[];
  rows?: unknown[][];
  value?: unknown;
  class?: string;
  params?: Params;
  parameters?: number;
  layers?: { name: string; class: string }[];
  training?: Training;
  /** Of an evaluator: how it does with each class. `groups` are the worst, if there are many. */
  by_class?: { classes: number; groups: ByAnswer[] };
}

/** What networks train on: "auto" is the GPU if there is one. */
export type Device = "auto" | "gpu" | "cpu";

/** How a network was trained. Scores are named like "loss", "accuracy" and "val_accuracy". */
export interface Training {
  device: string;
  seconds: number;
  rows: number;
  epochs: Record<string, number>[];
  /** Which epochs those are, from 1: a long training shows only some. Not in results from before 0.15. */
  at?: number[];
}

/** The GPU training can use; otherwise the reason there is none, if the server knows it. */
export interface Compute {
  gpu: string | null;
  reason: string | null;
}

/** The PyTorch that networks need. */
export interface Torch {
  version: "cpu" | "gpu" | null;
  /** Only in a copy from the installer. */
  changeable: boolean;
  installing: "cpu" | "gpu" | null;
  /** Null while it is not known. */
  percent: number | null;
  error: string | null;
}
export interface Update {
  current: string;
  checking: boolean;
  /** Null when there is nothing newer. */
  latest: string | null;
  notes: string;
  size: number | null;
  /** Null while nothing is being downloaded. */
  percent: number | null;
  ready: boolean;
  error: string | null;
}
/** A project that this computer keeps the same as on the server. */
export interface SyncedProject {
  id: string;
  /**
   * "changed" and "deleted": what happened on the server while it was changed here too.
   * "other_account": it is on the server already, and belongs to another account.
   */
  status: "synced" | "waiting" | "changed" | "deleted" | "other_account" | "problem";
  problem: string | null;
  /** A synced project uses this subflow. */
  needed: boolean;
  /** How often it was changed from the server since AI-NO started. */
  received: number;
}
type Listed = Pick<Project, "id" | "name" | "kind">;
export interface Sync {
  signed_in: boolean;
  /** Why the server could not be asked. */
  error: string | null;
  version: number;
  projects: SyncedProject[];
  /** On the server, and not wanted here. */
  /** How many are on the server and not here yet. */
  coming: number;
  elsewhere: Listed[];
  /** Not synced. */
  only_here: Listed[];
  /** Every new project is synced by itself. */
  sync_new: boolean;
  /** What runs of the server can use; null until it said so. */
  server_compute: Compute | null;
  /** Workflows can be run there. */
  server_runs: boolean;
  /** Inference flows can be published there. */
  server_serves: boolean;
}
export type SyncChoice = "here" | "server" | "both";

/** The name of the owner of an account. */
export interface AccountName {
  /** Null in an account from before it was asked. */
  first_name: string | null;
  last_name: string | null;
}
/** The account that this page, or this computer, is signed in to. */
export interface Me extends AccountName {
  /** Null for a guest. */
  email: string | null;
  /** These are only known on the user's own computer. */
  server?: string;
  /** Null until the server was asked. */
  server_version?: string | null;
  online?: boolean | null;
  /** The user chose to work offline. */
  offline?: boolean;
  notice?: string | null;
}
export interface Recovery {
  recovery_question: string;
  recovery_answer: string;
}
export interface NewAccount extends AccountName, Recovery {
  email: string;
  password: string;
}
export interface ChangePassword {
  current_password: string;
  password: string;
}
export type ChangeRecovery = Recovery & { current_password: string };
export interface Installation {
  can_quit: boolean;
  /** A workflow is, and closing would stop it. */
  running: boolean;
  torch: Torch;
  update: Update;
}

/** Where a workflow runs, and whose results are shown: here, or on the server that this computer syncs with. */
export type RunPlace = "here" | "there";
const at = (place: RunPlace) => (place === "there" ? "/server" : "");

/** The files that have to be sent before a workflow can run on the server, if that is why it was refused. */
export function filesNeeded(error: unknown): DataFile[] | null {
  const detail = error instanceof ApiError && error.status === 409 ? (error.detail as { files?: DataFile[] } | undefined) : undefined;
  return detail?.files ?? null;
}

export interface NodeResult {
  node_id: string;
  status: NodeStatus;
  message: string;
  error: string | null;
  stale: boolean;
  /** How long making it took, whichever run that was. */
  seconds?: number | null;
  outputs: Output[];
}

export interface PortDef {
  /** Never changes. An input's is what connections are saved under; outputs with the same key give the same value. */
  key: string;
  /** Only for showing. */
  name: string;
  /** The kind of value: "data", "model", "fitted_model", "preprocessor", "layer", … */
  type: string;
  /** An input's: the kinds of output it takes. */
  accepts?: string[];
}
export interface PortGroup {
  name: string;
  ports: PortDef[];
}
export interface ParamDef {
  name: string;
  type: string;
  default?: unknown;
  choices?: string[];
  extensions?: string[];
  /** Rarely changed: shown in the inspector's closed Advanced section. */
  advanced?: boolean;
}
export interface Component {
  id: number;
  name: string;
  displayed_name: string;
  description: string;
  category_name: string;
  /** The engine class that runs it: "model", "fit_model", … */
  type: string;
  /** What kind of node it is, within its section: "linear_models", "scaler", … */
  family: string;
  order: number;
  params: ParamDef[] | null;
  inputs: PortGroup[] | null;
  outputs: PortGroup[] | null;
  /** Whether an inference flow can have it. */
  in_inference?: boolean;
}

export type RunStatus =
  | "pending"
  | "running"
  | "cancelling"
  | "completed"
  | "completed_with_errors"
  | "failed"
  | "cancelled";

export interface RunStep {
  node_id: string;
  status: NodeStatus;
  error: string | null;
  /** It took its result from an earlier run, as nothing it depends on had changed. */
  reused?: boolean;
  /** Why a node that had a result was computed again; null the first time. */
  reason?: string | null;
  // A server of an earlier version does not say these.
  /** Null if there was nothing to do. */
  started_at?: string | null;
  /** How long it took, once it is over. */
  seconds?: number | null;
  /** While it runs, if it can tell. */
  progress?: StepProgress | null;
}
/** Batches of a training, or images that are read. */
export interface StepProgress {
  done: number;
  total: number;
  unit?: string;
  epoch?: number;
  epochs?: number;
  /** Of the last whole epoch. */
  scores?: Record<string, number> | null;
  /** Of the epochs so far, or some of them if there are many. */
  history?: Pick<Training, "epochs" | "at"> | null;
  /** About how many seconds, known after the first epoch. */
  left?: number | null;
}
export interface Run {
  id: string;
  status: RunStatus;
  error: string | null;
  /** The flows it runs: every node connected to one that has to run. */
  node_ids: string[];
  steps: RunStep[];
  /** How many nodes it runs, once it has started. */
  to_run?: number | null;
  started_at?: string | null;
  seconds?: number | null;
  /** The time where it runs, when this was sent. */
  now?: string;
  /** How many milliseconds that clock is ahead of the one here. */
  ahead?: number;
}
export interface RunSummary {
  scores?: { node: string; name: string; value: number }[];
  to_run?: number | null;
  id: string;
  status: RunStatus;
  error: string | null;
  seconds?: number | null;
  created_at: string | null;
}
/** A run in the list of all projects. */
export interface RecentRun {
  id: string;
  status: RunStatus;
  project_id: string;
  project: string;
  kind: Project["kind"];
  workflow_id: string;
  workflow: string;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
  seconds: number | null;
  to_run: number | null;
  /** How many of them are done, or will not run. */
  over: number;
  failed: number;
  /** The one that runs now, or the first that failed. */
  node: string | null;
  progress: StepProgress | null;
  error: string | null;
  scores: { node: string; name: string; value: number }[];
}
export interface Snapshot {
  id: string;
  version: number;
  label: string | null;
  is_current: boolean;
  node_count: number;
  created_at: string | null;
  last_used_at: string;
}
export interface DataFile {
  name: string;
  size: number;
}

/** Where a saved result can be seen: one workflow, a whole project, or all of the user's projects. */
export type Level = "workflow" | "project" | "user";
/** A level, with the project and workflow that are meant by "this" one. */
export interface Place {
  level: Level;
  project_id: string;
  workflow_id: string;
}
/** A result kept to be used again. */
export interface Saved {
  id: string;
  level: Level;
  name: string;
  description: string;
  node_name: string;
  kind: "data" | "model";
  /** The exact kind, like a port's type; null if it was not recorded. */
  port_type: string | null;
  /** The outputs of a node that were saved together. */
  outputs: PortDef[] | null;
  /** What it is downloaded as: "pth", "csv", "npz", "json", "joblib", or "zip" for several outputs. */
  format: string;
  /** What its Saver called it. A full path is a file in a folder of the user's own. */
  path: string | null;
  saved_at: string | null;
  /** A Saver replaces it on every run. */
  updates: boolean;
  /** The workflows with a Loader that reads it, and the inference flows that use it. */
  used_in: { project_id: string; project: string; kind?: Project["kind"]; workflow_id: string | null; workflow: string | null }[];
}
/** A folder of this computer; only the local edition can show one. */
export interface Folder {
  path: string;
  parent: string | null;
  folders: string[];
  files: string[];
  places: string[];
}
export interface Preferences {
  appearance: unknown;
  updated_at: string | null;
}

export const isActive = (status: RunStatus) =>
  status === "pending" || status === "running" || status === "cancelling";

// ── Session ─────────────────────────────────────────────────────────

interface Tokens {
  access_token: string;
  refresh_token: string;
}

const STORAGE_KEY = "aino.session";

export const session = {
  get(): Tokens | null {
    try {
      return JSON.parse(localStorage.getItem(STORAGE_KEY) ?? "null");
    } catch {
      return null;
    }
  },
  set(tokens: Tokens | null) {
    if (tokens) localStorage.setItem(STORAGE_KEY, JSON.stringify(tokens));
    else localStorage.removeItem(STORAGE_KEY);
  },
  /** Called when the server no longer accepts the stored session. */
  onExpired: () => {},
};

export class ApiError extends Error {
  constructor(
    readonly status: number,
    message: string,
    readonly detail?: unknown,
  ) {
    super(message);
  }
}

async function readError(response: Response): Promise<ApiError> {
  let message = msg.api.theServerAnsweredWith(response.status);
  let detail: unknown;
  try {
    ({ detail } = await response.json());
    if (typeof detail === "string") message = detail;
    else if (detail && typeof detail === "object" && "message" in detail && typeof detail.message === "string") {
      message = detail.message;
    }
    else if (Array.isArray(detail) && detail[0]?.msg) {
      message = `${detail[0].loc?.at(-1) ?? "Input"}: ${detail[0].msg}`;
    }
  } catch {
    // not JSON: keep the general message
  }
  if (response.status === 429) message = msg.api.tooManyRequestsWait;
  return new ApiError(response.status, message, detail);
}

let refreshing: Promise<boolean> | null = null;

async function renewSession(): Promise<boolean> {
  const tokens = session.get();
  if (!tokens) return false;
  const response = await fetch("/api/v1/auth/refresh", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ refresh_token: tokens.refresh_token }),
  });
  if (!response.ok) return false;
  session.set(await response.json());
  return true;
}

async function fetchFrom(path: string, init: RequestInit = {}): Promise<Response> {
  const attempt = async () => {
    const headers = new Headers(init.headers);
    const tokens = session.get();
    if (tokens) headers.set("Authorization", `Bearer ${tokens.access_token}`);
    if (typeof init.body === "string") headers.set("Content-Type", "application/json");
    try {
      return await fetch(`/api/v1${path}`, { ...init, headers });
    } catch (error) {
      if (init.signal?.aborted) throw error;
      throw new ApiError(0, msg.api.cantReachAiNo);
    }
  };

  let response = await attempt();
  if (response.status === 401 && session.get()) {
    // The refresh token works once, so simultaneous requests must share one renewal.
    refreshing ??= renewSession().finally(() => (refreshing = null));
    if (await refreshing) response = await attempt();
    if (response.status === 401) {
      session.set(null);
      session.onExpired();
    }
  }
  if (!response.ok) throw await readError(response);
  return response;
}

async function jsonFrom<T>(method: string, path: string, body?: unknown): Promise<T> {
  const response = await fetchFrom(path, {
    method,
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  return response.status === 204 ? (undefined as T) : response.json();
}

// Its type only says that it is an image; what kind is read from the file.
const sentImage = (image: File) => ({ method: "POST", body: image, headers: { "Content-Type": "image/*" } });

const query = (values: Record<string, string>) => `?${new URLSearchParams(values)}`;

/**
 * Everything the pages ask for. `prefix` is put in front of each path: with "/on-server" the same calls
 * are about the inference flows that are on the server, see `useApi`.
 */
const calls = (prefix: string) => {
  const send = (path: string, init?: RequestInit) => fetchFrom(prefix + path, init);
  const json = <T,>(method: string, path: string, body?: unknown) => jsonFrom<T>(method, prefix + path, body);
  return {
    compute: () => json<Compute>("GET", "/compute/"),
    device: (place: RunPlace) => json<{ device: Device }>("GET", `${at(place)}/compute/device`),
    setDevice: (device: Device, place: RunPlace) => json<{ device: Device }>("PUT", `${at(place)}/compute/device`, { device }),
    account: () => json<Me>("GET", "/account/"),
    accountName: (name: AccountName) => json<Me>("PUT", "/account/name", name),
    accountPassword: (values: ChangePassword) => json<Me>("PUT", "/account/password", values),
    accountRecovery: (values: ChangeRecovery) => json<Me>("PUT", "/account/recovery", values),
    me: () => json<Me>("GET", "/auth/me"),
    setMe: (name: AccountName) => json<Me>("PUT", "/auth/me", name),
    accountSignIn: (email: string, password: string) =>
      json<Me>("POST", "/account/sign-in", { email, password }),
    accountSignUp: (account: NewAccount) => json<Me>("POST", "/account/sign-up", account),
    accountQuestion: (email: string) => json<{ question: string }>("POST", "/account/recovery-question", { email }),
    accountReset: (email: string, answer: string, password: string) =>
      json<Me>("POST", "/account/reset-password", { email, answer, password }),
    workOffline: (on: boolean) => json<Me>("PUT", "/account/offline", { on }),
    accountSignOut: () => json<Me>("POST", "/account/sign-out"),
    sync: () => json<Sync>("GET", "/sync/"),
    syncNow: () => json("POST", "/sync/now"),
    switchSync: (id: string, on: boolean) => json<Sync>("PUT", `/sync/${id}`, { on }),
    syncNew: (on: boolean) => json<Sync>("PUT", "/sync/", { on }),
    syncAll: () => json<Sync>("POST", "/sync/all"),
    /** Leaves a project to the account that has it, and syncs a copy with this one. */
    syncCopy: (id: string) => json<Sync>("POST", `/sync/${id}/copy`),
    resolveSync: (id: string, keep: SyncChoice) => json<Sync>("POST", `/sync/${id}/resolve`, { keep }),
    installation: () => json<Installation>("GET", "/installation/"),
    /** Installs a version in the background, or removes the one there is. */
    setTorch: (version: Torch["version"]) => json<Installation>("PUT", "/installation/torch", { version }),
    cancelTorch: () => json<Installation>("DELETE", "/installation/torch/download"),
    checkForUpdate: () => json<Installation>("POST", "/installation/update/check"),
    downloadUpdate: () => json<Installation>("POST", "/installation/update/download"),
    cancelUpdate: () => json<Installation>("DELETE", "/installation/update/download"),
    /** AI-NO closes, and opens again as the new version. */
    installUpdate: () => json<Installation>("POST", "/installation/update/install"),
    quit: () => json("POST", "/installation/quit"),
    health: () => json<{ mode: "local" | "cloud"; version: string; build: string; can_run: boolean; can_serve: boolean; can_upload: boolean }>("GET", "/health"),

    async login(email: string, password: string) {
      const body = new URLSearchParams({ username: email, password });
      session.set(await (await send("/auth/login", { method: "POST", body })).json());
    },
    register: (account: NewAccount) => json("POST", "/auth/register", account),
    recoveryQuestion: (email: string) => json<{ question: string }>("POST", "/auth/recovery/question", { email }),
    resetPassword: (email: string, answer: string, password: string) =>
      json("POST", "/auth/recovery/reset", { email, answer, password }),
    /** Every other device is signed out; this one goes on with new tokens. */
    async changePassword(values: ChangePassword) {
      session.set(await (await send("/auth/password", { method: "PUT", body: JSON.stringify(values) })).json());
    },
    changeRecovery: (values: ChangeRecovery) => json("PUT", "/auth/recovery", values),
    async logout() {
      const tokens = session.get();
      if (tokens) {
        await json("POST", "/auth/logout", { refresh_token: tokens.refresh_token }).catch(() => {});
      }
      session.set(null);
    },

    /** On a server: a text for each project that is another one after a change. */
    changes: () => json<Record<string, string>>("GET", "/sync/changes"),
    components: () => json<Component[]>("GET", "/components/"),

    projects: () => json<ListedProject[]>("GET", "/projects/?limit=1000"),
    project: (id: string) => json<Project>("GET", `/projects/${id}`),
    projectNodes: (id: string) => json<ApiNode[]>("GET", `/nodes/${query({ project_id: id })}`),
    createProject: (name: string, description = "") =>
      json<Project>("POST", "/projects/", { name, description }),
    updateProject: (id: string, patch: { name?: string; description?: string }) =>
      json<Project>("PUT", `/projects/${id}`, patch),
    /** What is saved in it is deleted too, unless it moves up to the level `keep`. */
    deleteProject: (id: string, keep?: Level) =>
      json("DELETE", `/projects/${id}${keep ? query({ keep_saved: keep }) : ""}`),
    exportProject: async (id: string) =>
      (await send("/io/export-project", {
        method: "POST",
        body: JSON.stringify({ project_id: id, format: "json" }),
      })).blob(),
    importProject: (data: unknown, name: string) =>
      json<{ project_id: string }>("POST", "/io/import-project", { data, name }),

    inferenceFlows: () => json<InferenceFlow[]>("GET", "/inference/"),
    createInference: (name: string, description = "") => json<Project>("POST", "/inference/", { name, description }),
    inferenceDraft: (pid: string, wid: string, node_id: string) =>
      json<InferenceDraft>("POST", `/inference/from-training/preview${query({ project_id: pid, workflow_id: wid })}`, { node_id }),
    inferenceFromTraining: (pid: string, wid: string, node_id: string, name: string) =>
      json<Project>("POST", `/inference/from-training${query({ project_id: pid, workflow_id: wid })}`, { node_id, name }),
    /** Gives a flow made here before what was trained since. */
    updateInference: (pid: string, wid: string, node_id: string, flow_id: string) =>
      json<Project>("PUT", `/inference/from-training${query({ project_id: pid, workflow_id: wid })}`, { node_id, flow_id }),
    /** The same three for a flow on the server, of what was trained on this computer. */
    draftFromHere: (pid: string, wid: string, node_id: string) =>
      json<InferenceDraft>("POST", `/on-server/from-here/preview${query({ project_id: pid, workflow_id: wid })}`, { node_id }),
    inferenceFromHere: (pid: string, wid: string, node_id: string, name: string) =>
      json<Project>("POST", `/on-server/from-here${query({ project_id: pid, workflow_id: wid })}`, { node_id, name }),
    updateFromHere: (pid: string, wid: string, node_id: string, flow_id: string) =>
      json<Project>("PUT", `/on-server/from-here${query({ project_id: pid, workflow_id: wid })}`, { node_id, flow_id }),
    /** What publishing it now would say. It tries the flow, which can take some seconds. */
    checkInference: (id: string) => json<InferenceCheck>("GET", `/inference/${id}/check`),
    publishInference: (id: string, note: string, anyway: boolean) =>
      json<InferencePublished>("POST", `/inference/${id}/publish`, { note, anyway }),
    inferenceVersions: (id: string) => json<InferenceVersion[]>("GET", `/inference/${id}/versions`),
    tryInferenceVersion: (id: string, number: number) => json<InferenceVersion>("POST", `/inference/${id}/versions/${number}/try`),
    openInferenceVersion: (id: string, number: number) => json("POST", `/inference/${id}/versions/${number}/open`),
    deleteInferenceVersion: (id: string, number: number) => json("DELETE", `/inference/${id}/versions/${number}`),
    /** What the model of a flow can answer, if it classifies, and the names in its training data. */
    examples: (id: string) => json<Example[]>("GET", `/inference/${id}/examples`),
    tryExamples: (id: string) => json<Tried>("GET", `/inference/${id}/examples/tried`),
    /** From the file that a Data Loader is set to read. */
    imageClasses: (node: string) => json<ImageClasses>("GET", `/nodes/${node}/images`),
    imagesOf: (node: string, of: string, start: number) =>
      json<{ count: number; images: SmallImage[] }>("GET", `/nodes/${node}/images?${new URLSearchParams({ of, start: String(start) })}`),
    table: (node: string) => json<TableSummary>("GET", `/nodes/${node}/table`),
    tableRows: (node: string, start: number) => json<(string | null)[][]>("GET", `/nodes/${node}/table/rows?start=${start}`),
    exampleImage: async (id: string, example: string): Promise<Blob> =>
      (await send(`/inference/${id}/examples/${example}/image`)).blob(),
    addExamples: async (id: string, file: File, answer: string): Promise<Added> => {
      const body = new FormData();
      body.append("file", file);
      return (await send(`/inference/${id}/examples${query({ answer })}`, { method: "POST", body })).json();
    },
    /** Those that the training kept apart from the model. */
    addHeldOut: (id: string) => json<Added>("POST", `/inference/${id}/examples/held-out`),
    /** What the version in use can answer with; null if it gives numbers. */
    rightAnswers: (id: string) => json<{ classes: string[] | null }>("GET", `/inference/${id}/examples/answers`),
    /** What was sent to the endpoint, and the answer that is right. */
    addTriedExample: async (id: string, sent: Cell[] | File, answer: string): Promise<Added> => {
      const body = new FormData();
      body.append("answer", answer);
      if (sent instanceof File) body.append("file", sent);
      else body.append("row", JSON.stringify(sent));
      return (await send(`/inference/${id}/examples/one`, { method: "POST", body })).json();
    },
    deleteExample: (id: string, example: string) => json("DELETE", `/inference/${id}/examples/${example}`),
    deleteExamples: (id: string) => json("DELETE", `/inference/${id}/examples`),
    inferenceClasses: (id: string) => json<Record<string, string>>("GET", `/inference/${id}/classes`),
    endpoint: (id: string) => json<Endpoint | null>("GET", `/inference/${id}/endpoint`),
    /** A new flow from a version, published at once, so it has an address and a key of its own. */
    copyInferenceVersion: (id: string, number: number, name: string) =>
      json<InferenceCopied>("POST", `/inference/${id}/versions/${number}/copy`, { name }),
    updateEndpoint: (id: string, change: { name?: string; running?: boolean; version?: number }) =>
      json<Endpoint>("PATCH", `/inference/${id}/endpoint`, change),
    publicAccess: () => json<PublicAccess>("GET", "/public/"),
    makePublic: (id: string, token: string) => json<PublicAccess>("PUT", `/public/flows/${id}`, { token: token || null }),
    makePrivate: (id: string) => json<PublicAccess>("DELETE", `/public/flows/${id}`),
    forgetPublicToken: () => json<PublicAccess>("DELETE", "/public/token"),
    monitoring: (id: string, hours: number) => json<Monitoring>("GET", `/inference/${id}/endpoint/monitoring?hours=${hours}`),
    newEndpointKey: (id: string) => json<{ key: string }>("POST", `/inference/${id}/endpoint/key`),
    tryEndpoint: (id: string, rows: Cell[][]) => json<Predicted>("POST", `/inference/${id}/endpoint/try`, { rows }),
    /** Sends an image as it is, as a program would. */
    tryEndpointImage: async (id: string, image: File): Promise<Predicted> =>
      (await send(`/inference/${id}/endpoint/try`, sentImage(image))).json(),
    /** The image, made small enough to be kept in the Request. */
    sampleImage: async (id: string, image: File): Promise<string> =>
      (await (await send(`/inference/${id}/sample-image`, sentImage(image))).json()).sample,
    /** What was trained in any project, and saved. */
    trained: (flow: string) => json<Trained[]>("GET", `/inference/trained${query({ flow_id: flow })}`),
    /** Makes what a version has a saved result again. */
    takeTrained: (id: string, version: number, node: string) =>
      json<{ id: string }>("POST", `/inference/${id}/versions/${version}/trained/${node}`),
    subflows: () => json<Subflow[]>("GET", "/subflows/"),
    subflow: (id: string) => json<SubflowDetails>("GET", `/subflows/${id}`),
    createSubflow: (name: string, description = "") => json<Subflow>("POST", "/subflows/", { name, description }),
    copySubflow: (id: string, name: string, description: string, source: SubflowSource) =>
      json<Subflow>("POST", `/subflows/${id}/copy`, { name, description, ...source }),
    /** Its "subflow" node, then the nodes in it. */
    useSubflow: (id: string, pid: string, wid: string, place: { version?: number; location_x: number; location_y: number }) =>
      json<ApiNode[]>("POST", `/subflows/${id}/use${query({ project_id: pid, workflow_id: wid })}`, place),
    /** Make a published subflow of nodes in a workflow, and use it in their place if `replace`. */
    /** The inputs and outputs that a subflow of these nodes would have, and what each is for. */
    subflowPorts: (pid: string, wid: string, node_ids: string[]) =>
      json<FuturePorts>("POST", `/subflows/from-nodes/ports${query({ project_id: pid, workflow_id: wid })}`, { node_ids }),
    subflowFromNodes: (
      pid: string,
      wid: string,
      body: { name: string; description: string; node_ids: string[]; replace: boolean },
    ) => json<Subflow & { node_id: string | null }>("POST", `/subflows/from-nodes${query({ project_id: pid, workflow_id: wid })}`, body),
    subflowUses: (id: string) => json<SubflowUse[]>("GET", `/subflows/${id}/uses`),
    /** Move every older use to this version; gives the places left out because they are running. */
    updateSubflowUses: (id: string, version: number) =>
      json<{ updated: number; running: string[] }>("POST", `/subflows/${id}/update-uses`, { version }),
    subflowUpdate: (nodeId: string) => json<SubflowUpdate>("GET", `/nodes/${nodeId}/subflow-update`),
    updateSubflow: (nodeId: string, version: number) => json("POST", `/nodes/${nodeId}/subflow-update`, { version }),
    /** Turn a subflow in a workflow into ordinary nodes. */
    unpackSubflow: (nodeId: string) => json("POST", `/nodes/${nodeId}/unpack`),
    /** A published version with its nodes. */
    subflowVersion: (id: string, number: number) =>
      json<SubflowVersion & { nodes: { id: string; params: Params }[] }>("GET", `/subflows/${id}/versions/${number}`),
    /** In a used subflow: make parameters that were changed here follow the subflow again. */
    resetParams: (nodeId: string, params: string[]) => json<ApiNode>("POST", `/nodes/${nodeId}/reset-params`, { params }),
    deleteVersion: (id: string, number: number) => json("DELETE", `/subflows/${id}/versions/${number}`),
    publishSubflow: (id: string, note: string, untested: boolean) =>
      json<SubflowVersion>("POST", `/subflows/${id}/publish`, { note, untested }),

    workflows: (pid: string) => json<Workflow[]>("GET", `/workflows/${pid}/`),
    createWorkflow: (pid: string, name: string, description = "") =>
      json<Workflow>("POST", `/workflows/${pid}/`, { name, description }),
    updateWorkflow: (pid: string, wid: string, patch: { name?: string; description?: string; current_version?: number | null }) =>
      json<Workflow>("PUT", `/workflows/${pid}/${wid}`, patch),
    cloneWorkflow: (pid: string, wid: string, name: string, description?: string) =>
      json<Workflow>("POST", `/workflows/${pid}/${wid}/clone`, { name, description }),
    deleteWorkflow: (pid: string, wid: string, keep?: Level) =>
      json("DELETE", `/workflows/${pid}/${wid}${keep ? query({ keep_saved: keep }) : ""}`),

    nodes: (pid: string, wid: string) =>
      json<ApiNode[]>("GET", `/nodes/${query({ project_id: pid, workflow_id: wid })}`),
    createNode: (pid: string, wid: string, node: { node_name: string } & NodePatch) =>
      json<ApiNode>("POST", `/nodes/${query({ project_id: pid, workflow_id: wid })}`, node),
    /** Save edits of several nodes; those that are gone are missing from the answer. */
    updateNodes: (pid: string, edits: (NodePatch & { id: string })[]) =>
      json<{ updated: string[] }>("PUT", `/nodes/${query({ project_id: pid })}`, edits),
    deleteNode: (id: string) => json("DELETE", `/nodes/${id}`),

    results: (pid: string, wid: string, place: RunPlace) =>
      json<NodeResult[]>("GET", `${at(place)}/workflows/${pid}/${wid}/results`),
    /** On the server it can need files that are only here. See `filesNeeded`. */
    run: (pid: string, wid: string, nodeIds: string[], place: RunPlace, sendFiles = false) =>
      json<{ run_id: string }>("POST", `${at(place)}/workflows/${pid}/${wid}/run${sendFiles ? "?send_files=true" : ""}`, nodeIds),
    runs: (pid: string, wid: string, place: RunPlace) =>
      json<RunSummary[]>("GET", `${at(place)}/workflows/${pid}/${wid}/runs`),
    clearRuns: (pid: string, wid: string, only: "all" | "with_errors", place: RunPlace) =>
      json<{ deleted: number }>("DELETE", `${at(place)}/workflows/${pid}/${wid}/runs${query({ only })}`),
    recentRuns: (place: RunPlace) => json<{ runs: RecentRun[]; now: string }>("GET", `${at(place)}/workflows/runs/recent`),
    runDetails: (id: string, place: RunPlace) => json<Run>("GET", `${at(place)}/workflows/runs/${id}`),
    cancelRun: (id: string, place: RunPlace) => json<{ status: RunStatus }>("POST", `${at(place)}/workflows/runs/${id}/cancel`),

    snapshots: (pid: string, wid: string) =>
      json<Snapshot[]>("GET", `/workflows/${pid}/${wid}/snapshots`),
    saveSnapshot: (pid: string, wid: string, label: string, evictId?: string) =>
      json<Snapshot>(
        "POST",
        `/workflows/${pid}/${wid}/snapshots${query({ label, ...(evictId ? { evict_id: evictId } : {}) })}`,
      ),
    restoreSnapshot: (pid: string, wid: string, id: string) =>
      json("POST", `/workflows/${pid}/${wid}/snapshots/${id}/restore`),
    deleteSnapshot: (pid: string, wid: string, id: string) =>
      json("DELETE", `/workflows/${pid}/${wid}/snapshots/${id}`),

    saved: (pid: string, wid = "") =>
      json<Saved[]>("GET", `/nodes/saved${query({ project_id: pid, ...(wid ? { workflow_id: wid } : {}) })}`),
    /** `node` is an output, as "node_id:key". */
    /** One output of a node, or several kept together. */
    saveResult: (place: Place, node: string, ports: string[], name: string, description: string, replace: boolean) =>
      json<Saved>("POST", "/nodes/saved", { ...place, node, ports, name, description, replace }),
    moveSaved: (id: string, place: Place) => json<Saved>("POST", `/nodes/saved/${id}/move`, place),
    copySaved: (id: string, place: Place, name: string) =>
      json<Saved>("POST", `/nodes/saved/${id}/copy`, { ...place, name }),
    downloadSaved: async (id: string) => (await send(`/nodes/saved/${id}/download`)).blob(),
    /** Outputs of a node as a file, and its format: the one that suits the output, or a zip file of several. */
    downloadResult: async (node: string, ports: string[], place: RunPlace) => {
      const wanted = new URLSearchParams(ports.map((port) => ["port", port]));
      const response = await send(`${at(place)}/nodes/${node}/download?${wanted}`);
      const format = /\.(\w+)"?$/.exec(response.headers.get("Content-Disposition") ?? "")?.[1] ?? "bin";
      return { blob: await response.blob(), format };
    },
    deleteSaved: (id: string) => json("DELETE", `/nodes/saved/${id}`),
    /** What is in a zip file of outputs on this computer. */
    outputsIn: (path: string) => json<PortDef[]>("GET", `/folders/outputs${query({ path })}`),
    folder: (path: string, extensions = "") =>
      json<Folder>("GET", `/folders/${query({ path, extensions })}`),

    preferences: () => json<Preferences>("GET", "/preferences/"),
    savePreferences: (preferences: Preferences) =>
      json<Preferences>("PUT", "/preferences/", preferences),

    files: (pid: string) => json<DataFile[]>("GET", `/files/${query({ project_id: pid })}`),
    async uploadFile(pid: string, file: File, overwrite: boolean) {
      const body = new FormData();
      body.append("file", file);
      const path = `/files/${query({ project_id: pid, overwrite: String(overwrite) })}`;
      return (await (await send(path, { method: "POST", body })).json()) as DataFile;
    },
    deleteFile: (pid: string, name: string) =>
      json("DELETE", `/files/${encodeURIComponent(name)}${query({ project_id: pid })}`),
  };
};
export type Api = ReturnType<typeof calls>;
export const api = calls("");
/** For what is only on the server that this computer syncs with. */
export const serverApi: Api = calls("/on-server");

/** Split a server-sent event stream into messages; returns the unfinished rest. */
export function readEvents(buffer: string, onData: (data: string) => void): string {
  const blocks = buffer.split("\n\n");
  const rest = blocks.pop() ?? "";
  for (const block of blocks) {
    const data = block
      .split("\n")
      .filter((line) => line.startsWith("data: "))
      .map((line) => line.slice(6))
      .join("\n");
    if (data) onData(data);
  }
  return rest;
}

/**
 * Follow a run until it ends. The server sends the complete state every time, so
 * reconnecting after a lost connection is all it takes to be up to date again.
 * (`EventSource` cannot send the Authorization header, hence `fetch`.)
 */
export async function followRun(id: string, onState: (run: Run) => void, signal: AbortSignal, place: RunPlace, api: Api) {
  let finished = false;
  const received = (run: Run) => onState({ ...run, ahead: run.now ? new Date(run.now).getTime() - Date.now() : 0 });
  for (let failures = 0; !finished && !signal.aborted; ) {
    try {
      if (place === "there" || api === serverApi) {
        const run = await api.runDetails(id, place);
        if (signal.aborted) return;
        failures = 0;
        finished = !isActive(run.status);
        received(run);
        if (!finished) await new Promise((resolve) => setTimeout(resolve, 1000));
        continue;
      }
      const response = await fetchFrom(`/workflows/runs/${id}/stream`, { signal });
      const reader = response.body!.pipeThrough(new TextDecoderStream()).getReader();
      let buffer = "";
      for (;;) {
        const { done, value } = await reader.read();
        if (done) break;
        failures = 0;
        buffer = readEvents(buffer + value, (data) => {
          const run: Run = JSON.parse(data);
          finished = !isActive(run.status);
          received(run);
        });
      }
    } catch (error) {
      if (signal.aborted) return;
      if (error instanceof ApiError && error.status >= 400 && error.status < 500) throw error;
    }
    if (!finished) {
      failures += 1;
      await new Promise((resolve) => setTimeout(resolve, Math.min(500 * 2 ** failures, 10_000)));
    }
  }
}
