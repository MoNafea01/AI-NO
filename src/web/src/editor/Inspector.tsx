import { componentName, componentText, typeName } from "../i18n/nodes";
import { msg } from "../i18n";
import { Icon } from "../icons";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { useAccount } from "../App";
import { ApiError, type ApiNode, type Component, type Level, type Output, type ParamDef, type Training } from "../api";
import { useApi } from "../where";
import {
  changedParams, describe, findOutput, formatValue, inOrder, isInferenceEnd, isSubflowPort, missingInputs, needsData, parseParam, portLabel, recomputedIn,
  loadedOutputs, outputLayout, outputPorts, sameParam, savedName, showParam,
  runningSteps, timeText,
} from "../graph";
import { epochsAt, trainingScores } from "../training";
import { StepState } from "./Progress";
import { TrainingChart } from "./TrainingChart";
import "./data-preview.css";
import { useSync } from "../Sync";
import { errorText, FormDialog, useToast } from "../ui";
import { CAN_START_INFERENCE, CreateInference } from "./CreateInference";
import { ViewImages } from "./Images";
import { ViewTable } from "./Table";
import { AnswerBars } from "./AnswerBars";
import { ClassNames, RequestTakes, TrainedPicker } from "./InferenceNodes";
import { SavedPicker, SavePlace } from "./Places";
import { Layouts } from "./Layouts";
import { LevelField } from "./Saved";
import { DownloadResult, SaveResult } from "./SaveResult";
import { Section } from "./Section";
import { focusField, type WorkflowStore } from "./useWorkflow";

export function TitleInput({ title, onChange }: { title: string; onChange: (title: string) => void }) {
  return (
    <input
      key={title}
      className="title-input"
      aria-label={msg.inspector.nodeName}
      dir="auto"
      defaultValue={title}
      onBlur={(e) => {
        const value = e.target.value.trim();
        if (value && value !== title) onChange(value);
        else e.target.value = title;
      }}
      onKeyDown={(e) => e.key === "Enter" && e.currentTarget.blur()}
    />
  );
}

export function Inspector(props: {
  node: ApiNode;
  component: Component | undefined;
  store: WorkflowStore;
  onDuplicate: () => void;
  /** Whether its result can be saved for a Loader. */
  canSave: boolean;
  /** What to call an inference flow made from here; without it, none can be made. */
  inferenceName?: string;
}) {
  const { node, component, store } = props;
  const { canRun, canServe } = useAccount();
  const serverServes = useSync()?.server_serves ?? false;
  const [saving, setSaving] = useState(false);
  const [creating, setCreating] = useState(false);
  const result = store.results.get(node.id);
  const kind = component ? componentName(component) : node.node_name;
  const name = node.gui_meta?.displayed_name;
  const title = !name || name === node.node_name || typeName(node.node_name, name) ? kind : name;
  const error = node.status === "failed" || node.status === "skipped" ? result?.error : null;
  const missing = missingInputs(node, component);
  const ports = outputPorts(component, outputLayout(node, component, []), [], node.gui_meta?.output_order);
  const ranAgain = recomputedIn(store.run).get(node.id);
  const stale = result?.stale || node.status === "pending";
  const working = runningSteps(store.run).get(node.id);
  const chooseData = needsData(node) && (
    <button className="link choose-data" onClick={(e) => {
      const field = e.currentTarget.closest(".inspector")?.querySelector<HTMLElement>("[name=dataset_name]");
      if (field) focusField(field);
    }}>
      {msg.inspector.chooseData}
    </button>
  );
  const metric = node.node_name === "evaluator"
    ? result?.message?.match(/^(\w+) score$/)?.[1] ?? (stale ? undefined : String(node.params?.metric ?? "accuracy"))
    : undefined;

  return (
    <aside className="inspector" aria-label={msg.inspector.selectedNode}>
      <div className="node-title">
        <TitleInput title={title} onChange={(name) => store.patch(node.id, { displayed_name: name })} />
      </div>
      <header>
        {title.trim().toLowerCase() !== kind.trim().toLowerCase() && <small>{kind}</small>}
        {component?.description && <p>{componentText(component)}</p>}
      </header>

      {store.resultsError ? (
        <section className="problem result-status" role="alert">
          <h3>{msg.inspector.couldntLoadResults}</h3>
          <p>{errorText(store.resultsError)}</p>
          <button className="button" disabled={store.loadingResults} onClick={() => void store.refreshResults()}>
            {store.loadingResults ? msg.inspector.retrying : msg.inspector.retry}
          </button>
        </section>
      ) : store.loadingResults && !result && <p role="status">{msg.inspector.loadingResults}</p>}
      {working && <StepState step={working} run={store.run!} />}
      {error && (
        <section className="problem" role="alert">
          <h3>{node.status === "failed" ? msg.inspector.thisNodeFailed : msg.inspector.thisNodeWasSkipped}</h3>
          <p>{error}</p>
          {chooseData}
        </section>
      )}
      {missing.length > 0 && node.node_name === "subflow_input" && (
        <p className="todo-text">{msg.inspector.connectAnyValueYou}</p>
      )}
      {missing.length > 0 && node.node_name !== "subflow_input" && (
        <p className="todo-text">
          {msg.inspector.needsDragFromAn(missing.join(", "))}
        </p>
      )}

      {!error && chooseData && <p className="todo-text">{msg.inspector.chooseABuiltIn} {chooseData}</p>}

      <Params node={node} component={component} store={store} />
      {node.node_name === "inference_request" && <RequestTakes node={node} store={store} />}
      {node.node_name === "inference_trained" && <TrainedPicker node={node} store={store} />}
      {node.node_name === "inference_response" && <ClassNames node={node} store={store} />}
      <Layouts node={node} component={component} store={store} />

      {!!result?.outputs.length && (
        <Section title={msg.inspector.result}>
          {node.status === "completed" && !stale && ranAgain && (
            <p className="hint" dir="auto">
              {msg.inspector.ranAgain(ranAgain)}
            </p>
          )}
          {stale && <p className="hint">{msg.inspector.fromBeforeYourChanges}</p>}
          {!stale && node.status === "completed" && result.seconds != null && (
            <p className="hint">{msg.inspector.took(timeText(result.seconds))}</p>
          )}
          <div className={stale ? "old-result" : undefined}>
            {usesImages(node.params) && <p className="hint">{result.message}</p>}
            {component && !component.outputs?.length && !isSubflowPort(node) && !isInferenceEnd(node) ? (
              <p className="saved-to">{result.message}</p>
            ) : (
              inOrder(result.outputs, node.gui_meta?.output_order, (o) => o.port).map((o) => (
                <OutputView key={`${o.port}/${o.item ?? ""}`} output={o} name={outputName(o, component)} metric={metric} />
              ))
            )}
          </div>
        </Section>
      )}

      <footer>
        {canRun && (
          <button
            className="button"
            disabled={store.running || store.starting || store.saveState === "failed"}
            aria-disabled={store.invalid || undefined}
            title={msg.inspector.runsWhatThisNeeds}
            onClick={() => void store.start([node.id])}
          >
            <Icon name="play" />
            {msg.inspector.runFromHere}
          </button>
        )}
        {props.inferenceName && (store.place === "here" ? canServe : serverServes) && CAN_START_INFERENCE.includes(node.node_name) && (
          <button
            className="button"
            disabled={store.running}
            title={msg.inspector.makesAFlowThat}
            onClick={() => setCreating(true)}
          >
            {msg.inspector.createInferenceFlow}
          </button>
        )}
        {!isInferenceEnd(node) && (
          <button className="button quiet" onClick={props.onDuplicate}>
            <Icon name="copy" />
            {msg.inspector.duplicate}
          </button>
        )}
        {node.status === "completed" && ports.length > 0 && (
          <>
            {props.canSave && store.place === "here" && (
              <button className="button quiet" onClick={() => setSaving(true)}>
                <Icon name="saved" />
                {msg.inspector.saveResult}
              </button>
            )}
            <DownloadResult nodeId={node.id} title={title} ports={ports} place={store.place} />
          </>
        )}
        <button className="button quiet danger-text" disabled={store.locked.has(node.id)} onClick={() => store.remove([node.id])}>
          <Icon name="trash" />
          {msg.inspector.deleteText}
        </button>
      </footer>

      {creating && (
        <CreateInference nodeId={node.id} name={props.inferenceName!} store={store} onClose={() => setCreating(false)} />
      )}
      {saving && (
        <SaveResult
          nodeId={node.id}
          title={title}
          ports={ports}
          here={{ project_id: store.pid, workflow_id: store.wid }}
          onClose={() => setSaving(false)}
        />
      )}
    </aside>
  );
}

const usesImages = (params: ApiNode["params"]) =>
  String(params?.dataset_path ?? "").toLowerCase().endsWith(".zip");

function outputName(output: Output, component: Component | undefined): string {
  const name = portLabel(findOutput(component, output.port)?.name ?? msg.inspector.result);
  return output.item === undefined ? name : `${name} ${output.item + 1}`;
}

// ── Parameters ──────────────────────────────────────────────────────

/** What can be set in a node. A value it still holds of a parameter that is gone has no effect, so it is left out. */
export const paramsOf = (component?: Component): ParamDef[] => component?.params ?? [];

export function Params(props: {
  node: ApiNode;
  component?: Component;
  store: WorkflowStore;
  /** In a used subflow: how the subflow has them. */
  originals?: Record<string, unknown>;
  /** Among other nodes, so without a title. */
  plain?: boolean;
}) {
  const { node, component, store, originals } = props;
  const values = node.params ?? {};
  const params = paramsOf(component);
  if (!params.length) return null;

  const set = (name: string, value: unknown) =>
    store.patch(node.id, { params: changedParams(node, name, value) });
  // Nodes made before these settings existed do not have them, and use the default.
  const valueOf = (p: ParamDef) => values[p.name] ?? (usedBefore(node.node_name, p.name) ? p.default : undefined);

  const field = (p: ParamDef) => {
    const value = valueOf(p);
    if (p.type === "path") {
      return <FilePicker key={p.name} node={node} pid={store.pid} value={value} onChange={(v) => set(p.name, v)} />;
    }
    if (p.type === "path_folder") {
      return <SavePlace key={p.name} value={showParam(value)} onChange={(v) => set(p.name, v)} />;
    }
    if (p.type === "path_file") {
      // One or the other: a saved result, or a file of the user's own.
      const { saved_id: _saved, outputs: _outputs, ...others } = values;
      return (
        <SavedPicker key={p.name} pid={store.pid} wid={store.wid} value={savedName(values)} outputs={loadedOutputs(node)}
          onChange={(id, path, outputs, kind) =>
            store.load(node.id, { ...others, ...(id ? { saved_id: id } : {}), ...(outputs ? { outputs } : {}), [p.name]: path }, kind)
          }
        />
      );
    }
    // A file replaces the built-in dataset, so this choice would have no effect.
    if (p.name === "dataset_name" && values.dataset_path) return null;
    if (p.name.startsWith("image") && !usesImages(values)) return null;
    // The loader's seed only picks images, or makes up a dataset.
    if (p.name === "random_state" && node.node_name === "data_loader" && !usesImages(values)) {
      if (values.dataset_path || !String(values.dataset_name ?? "").startsWith("make_")) return null;
    }
    if (p.name === "level") {
      return <LevelField key={p.name} value={String(value) as Level} onChange={(v) => set(p.name, v)} />;
    }
    return <Param key={p.name} param={p} value={value} markInvalid={store.markInvalid} onChange={(v) => set(p.name, v)} />;
  };

  /** The field, and the way back if it was changed where the subflow is used. */
  const marked = (p: ParamDef) => {
    const element = field(p);
    const names = p.type === "path_file" ? [p.name, "saved_id", "outputs"] : [p.name];
    if (!element || !originals || names.every((n) => sameParam(values[n], originals[n]))) return element;
    const original = p.type === "path_file" ? "" : showParam(originals[p.name]);
    return (
      <div key={p.name} className="changed-param">
        {element}
        <small>
          {msg.inspector.changedHere}{" "}
          <button type="button" className="link" onClick={() => void store.resetParams(node.id, names)}>
            {msg.inspector.useTheSubflows}{original && <bdi>: {original}</bdi>}
          </button>
        </small>
      </div>
    );
  };

  const fields = params.map((p) => ({ p, element: marked(p) })).filter((f) => f.element);
  const basic = fields.filter((f) => !f.p.advanced);
  const advanced = fields.filter((f) => f.p.advanced);
  const changed = advanced.filter(({ p }) =>
    originals ? !sameParam(values[p.name], originals[p.name]) : showParam(valueOf(p)) !== showParam(p.default),
  ).length;
  return (
    <fieldset className="params" disabled={store.locked.has(node.id)}>
      {!props.plain && store.locked.has(node.id) && (
        <p className="hint">{msg.inspector.thisFlowIsRunning}</p>
      )}
      {props.plain && basic.map((f) => f.element)}
      {!props.plain && basic.length > 0 && (
        <Section title={msg.inspector.parameters} note={String(basic.length)}>
          {basic.map((f) => f.element)}
        </Section>
      )}
      {advanced.length > 0 && (
        <Section title={msg.inspector.advanced} note={changed ? msg.inspector.changed(changed) : String(advanced.length)} closedAtFirst>
          {advanced.map((f) => f.element)}
        </Section>
      )}
    </fieldset>
  );
}

const NEWER = new Set(["file_name", "layer", "image_size", "images_per_class", "shuffle", "max_iter", "level"]);
/** These always used the seed 42, before it could be changed. */
const SEEDED = new Set(["data_loader", "sequential_model", "nn_fitter"]);
const usedBefore = (node: string, param: string) =>
  NEWER.has(param) || (param === "random_state" && SEEDED.has(node));

function FilePicker(props: { node: ApiNode; pid: string; value: unknown; onChange: (value: string) => void }) {
  const api = useApi();
  const { canUpload } = useAccount();
  const files = useQuery({ queryKey: ["files", props.pid], queryFn: () => api.files(props.pid), enabled: canUpload });
  const queryClient = useQueryClient();
  const toast = useToast();
  const chooser = useRef<HTMLInputElement>(null);
  const [busy, setBusy] = useState(false);
  const [replacing, setReplacing] = useState<File | null>(null);
  const value = showParam(props.value);
  const names = (files.data ?? []).map((f) => f.name);

  // The file goes to the project, as from the Data tab, and this node reads it.
  async function upload(file: File, overwrite = false) {
    setBusy(true);
    try {
      const { name } = await api.uploadFile(props.pid, file, overwrite); // not always the file's own
      await queryClient.invalidateQueries({ queryKey: ["files", props.pid] });
      props.onChange(name);
    } catch (e) {
      if (!overwrite && e instanceof ApiError && e.status === 409) setReplacing(file);
      else if (overwrite) throw e;
      else toast(errorText(e), { tone: "bad" });
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <label className="field">
        {msg.inspector.yourFile}
        <select value={value} onChange={(e) => props.onChange(e.target.value)}>
          <option value="">{msg.inspector.noneUseABuilt}</option>
          {value && !names.includes(value) && (
            <option value={value}>
              {value}
              {files.data ? " (missing)" : ""}
            </option>
          )}
          {names.map((n) => (
            <option key={n}>{n}</option>
          ))}
        </select>
      </label>
      {canUpload && (
        <div className="upload-here">
          <button type="button" className="button" disabled={busy} onClick={() => chooser.current?.click()}>
            <Icon name="upload" />
            {busy ? msg.inspector.uploading : msg.inspector.uploadAFile}
          </button>
          <small>{msg.inspector.csvTsvExcelOr}</small>
          <input
            ref={chooser}
            type="file"
            hidden
            accept=".csv,.tsv,.xlsx,.zip"
            onChange={(e) => {
              const file = e.target.files?.[0];
              if (file) void upload(file);
              e.target.value = "";
            }}
          />
        </div>
      )}
      {canUpload && names.includes(value) && usesImages(props.node.params) && <ViewImages node={props.node} />}
      {canUpload && names.includes(value) && /\.(csv|tsv|xlsx)$/i.test(value) && <ViewTable node={props.node} />}
      {replacing && (
        <FormDialog
          title={msg.inspector.replace(replacing.name)}
          submit={msg.inspector.replaceFile}
          onClose={() => setReplacing(null)}
          onSubmit={() => upload(replacing, true)}
        >
          <p>{msg.inspector.thisProjectAlreadyHas}</p>
        </FormDialog>
      )}
    </>
  );
}

const HINTS: Record<string, string> = {
  get tuple() { return msg.inspector.numbersSeparatedByCommas; },
  get list_int() { return msg.inspector.wholeNumbersSeparatedBy; },
  get list_str() { return msg.inspector.namesSeparatedByCommas; },
};

/** What a number means where its name does not say it. */
const EXPLAINED: Record<string, string> = {
  get image_size() { return msg.inspector.everyImageIsResized; },
  get images_per_class() { return msg.inspector.n0UsesAllOf; },
  get file_name() { return msg.inspector.leaveEmptyToUse; },
  get epochs() { return msg.inspector.howManyTimesThe; },
  get validation_split() { return msg.inspector.shareOfTheRows; },
  get random_state() { return msg.inspector.theSameNumberGives; },
  get max_iter() { return msg.inspector.raiseItIfTraining; },
};

function Param({ param, value, onChange, markInvalid }: {
  param: ParamDef;
  value: unknown;
  onChange: (v: unknown) => void;
  markInvalid: WorkflowStore["markInvalid"];
}) {
  const [error, setError] = useState("");
  useEffect(() => {
    if (error) return markInvalid();
  }, [error, markInvalid]);
  const label = portLabel(param.name);
  const shown = showParam(value);
  const isNumber = param.type === "int" || param.type === "float";
  const hint = EXPLAINED[param.name] ?? HINTS[param.type];
  const validate = (text: string, commit = false) => {
    try {
      const next = parseParam(param.type, text);
      setError("");
      if (commit && showParam(next) !== shown) onChange(next);
    } catch (problem) {
      setError((problem as Error).message);
    }
  };

  if (param.type === "bool") {
    return (
      <label className="field check">
        <input type="checkbox" checked={value === true} onChange={(e) => onChange(e.target.checked)} />
        {label}
      </label>
    );
  }
  if (param.choices?.length) {
    const choices = param.choices.map(String);
    return (
      <label className="field">
        {label}
        <select
          name={param.name}
          value={shown}
          onChange={(e) => onChange(param.type === "list_str" ? [e.target.value] : e.target.value)}
        >
          {!choices.includes(shown) && <option value={shown}>{shown || msg.inspector.choose}</option>}
          {choices.map((c) => (
            <option key={c}>{c}</option>
          ))}
        </select>
      </label>
    );
  }
  return (
    <label className="field">
      {label}
      <input
        key={shown}
        defaultValue={shown}
        dir="auto"
        inputMode={isNumber ? "decimal" : undefined}
        placeholder={isNumber ? msg.inspector.automatic : undefined}
        aria-invalid={!!error}
        onChange={(e) => validate(e.target.value)}
        onBlur={(e) => validate(e.target.value, true)}
        onKeyDown={(e) => e.key === "Enter" && e.currentTarget.blur()}
      />
      {error ? (
        <small className="error">{error}</small>
      ) : (
        hint && <small>{hint}</small>
      )}
    </label>
  );
}

// ── Results ─────────────────────────────────────────────────────────

const METRIC_NAMES: Record<string, string> = { f1: "F1", r2: "R²", mse: "MSE", mae: "MAE", rmse: "RMSE" };
const RATIOS = new Set(["accuracy", "recall", "precision", "f1"]);

export function OutputView({ output, name, metric }: { output: Output; name: string; metric?: string }) {
  if (output.kind === "none") return null;
  if (output.kind === "scalar") {
    return (
      <div className="output">
        <h4>{metric ? METRIC_NAMES[metric] ?? portLabel(metric) : name}</h4>
        <output className="big-value">
          {metric && RATIOS.has(metric) && typeof output.value === "number"
            ? output.value.toLocaleString("en", { style: "percent", maximumFractionDigits: 1 })
            : formatValue(output.value)}
        </output>
        {output.by_class && (
          <>
            <h4>{msg.inspector.byRightAnswer}</h4>
            <AnswerBars groups={output.by_class.groups} />
            {output.by_class.classes > output.by_class.groups.length && (
              <small>
                {msg.inspector.theWorstOfClasses(output.by_class.groups.length, output.by_class.classes.toLocaleString("en"))}
              </small>
            )}
          </>
        )}
      </div>
    );
  }
  return (
    <div className="output">
      <h4>
        {name} <span>{describe(output)}</span>
      </h4>
      {!!output.rows?.length && <Rows output={output} />}
      {output.training && <TrainingView training={output.training} />}
      {!!output.layers?.length && (
        <>
          <ol className="layers">
            {output.layers.map((l) => (
              <li key={l.name}>{l.class}</li>
            ))}
          </ol>
          <details className="layer-ids">
            <summary>{msg.inspector.layerIds}</summary>
            <ol>
              {output.layers.map((l) => (
                <li key={l.name}>
                  <code>{l.name}</code>
                </li>
              ))}
            </ol>
          </details>
        </>
      )}
      {output.params && Object.keys(output.params).length > 0 && (
        <details>
          <summary>{msg.inspector.allSettingsUsed}</summary>
          <dl>
            {Object.entries(output.params).map(([key, value]) => (
              <div key={key}>
                <dt>{key}</dt>
                <dd>{formatValue(value)}</dd>
              </div>
            ))}
          </dl>
        </details>
      )}
    </div>
  );
}

export function TrainingView({ training }: { training: Training }) {
  const at = epochsAt(training);
  const total = at.at(-1) ?? 0;
  // One score at a time: what it learned and what was kept aside then fit side by side.
  const scores = trainingScores(training);
  const [chosen, setChosen] = useState("");
  const score = scores.find((s) => s.name === chosen) ?? scores[0];
  return (
    <>
      <p className="hint">
        {msg.inspector.rows(msg.amount.row(training.rows), msg.amount.epoch(total))}{" "}{msg.inspector.inOn(timeText(training.seconds), training.device)}
      </p>
      <TrainingChart training={training} />
      {total > at.length && <p className="hint">{msg.inspector.theTableShowsOf(at.length, total.toLocaleString("en"))}</p>}
      {score && (
        <div className="training-log">
          {scores.length > 1 && (
            <label>
              {msg.inspector.scoreInTheTable}
              <select value={score.name} onChange={(e) => setChosen(e.target.value)}>
                {scores.map((s) => (
                  <option key={s.name}>{s.name}</option>
                ))}
              </select>
            </label>
          )}
          <div className="table-scroll" tabIndex={0} role="region" aria-label={msg.inspector.progressOfTheTraining}>
            <table aria-label={score.name}>
              <thead>
                <tr>
                  <th>{msg.inspector.epoch}</th>
                  <th>{msg.inspector.training}</th>
                  {score.checked && <th>{msg.inspector.validation}</th>}
                </tr>
              </thead>
              <tbody>
                {score.learned.map((value, i) => (
                  <tr key={i}>
                    <td>{at[i]}</td>
                    <td>{formatValue(value)}</td>
                    {score.checked && <td>{formatValue(score.checked[i])}</td>}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </>
  );
}

function Rows({ output }: { output: Output }) {
  const rows = output.rows!.map((r) => (Array.isArray(r) ? r : [r]));
  const total = output.shape?.[0] ?? rows.length;
  return (
    <>
      <div className="table-scroll" tabIndex={0} role="region" aria-label={msg.inspector.firstRows}>
        <table>
          {!!output.columns?.length && (
            <thead>
              <tr>
                {output.columns.map((c, i) => (
                  <th key={i}>{String(c)}</th>
                ))}
              </tr>
            </thead>
          )}
          <tbody>
            {rows.map((row, i) => (
              <tr key={i}>
                {row.map((cell, j) => (
                  <td key={j}>{formatValue(cell)}</td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {total > rows.length && (
        <small>
          {msg.inspector.firstOfRows(rows.length, total.toLocaleString("en"))}
        </small>
      )}
    </>
  );
}
