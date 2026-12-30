import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useRef, useState } from "react";
import "./endpoint-layout.css";
import { type Api, type ApiNode, type Trained } from "../api";
import { useApi } from "../where";
import { carries, type Cell, type Column, imageOf, isFullPath, NEW_IMAGE, newColumns, nodeTitle, parseCell, requestOf } from "../graph";
import { whichText } from "../golden";
import { errorText, Menu } from "../ui";
import { dragged, type NewNode } from "./dnd";
import { Section } from "./Section";
import type { WorkflowStore } from "./useWorkflow";

// Something may have been saved in another flow since the last look.
export const trainedQuery = (api: Api, flow: string) => ({ queryKey: ["trained", flow], queryFn: () => api.trained(flow), staleTime: 0 });

const KINDS: [Trained["port_type"], string][] = [
  ["fitted_model", "Models"],
  ["fitted_preprocessor", "Preprocessors"],
];

/** Those of this flow first, as they are the ones that are mixed up. */
const groupsOf = (all: Trained[]) =>
  [true, false].flatMap((here) =>
    KINDS.map(([type, title]) => ({
      title: `${title} ${here ? "of this flow" : "saved elsewhere"}`,
      items: all.filter((t) => t.here === here && t.port_type === type),
    })),
  ).filter((group) => group.items.length);

function NothingTrained() {
  return (
    <p className="hint">
      Nothing trained is saved yet. In a project, run the workflow, select the node that fitted the model or the
      preprocessor, and choose Save result.
    </p>
  );
}

function useTrained(flow: string) {
  const api = useApi();
  const { data, error } = useQuery(trainedQuery(api, flow));
  const versions = useQuery({ queryKey: ["inference-versions", flow], queryFn: () => api.inferenceVersions(flow) }).data;
  return { data, error, versions };
}

/** What was trained in any project. Adding one makes a node that holds it. */
export function TrainedTab(props: { pid: string; onAdd: (item: NewNode) => void; onRemove: (item: NewNode) => void }) {
  const { pid, onAdd, onRemove } = props;
  const { data, error, versions } = useTrained(pid);
  const kept = data?.filter((t) => t.id); // the others are only left in a version
  return (
    <div className="palette-body">
      {error && <p className="error">{errorText(error)}</p>}
      {kept?.length === 0 && <NothingTrained />}
      {groupsOf(kept ?? []).map(({ title, items }) => (
        <details key={title} open>
          <summary>
            {title} <small>{items.length}</small>
          </summary>
          {items.map((t) => {
            const item: NewNode = { kind: "trained", id: t.id!, name: t.name };
            return (
              <div className="palette-row" key={t.id}>
                <button className={`palette-item ${carries(t.port_type)}`} onClick={() => onAdd(item)} {...dragged(item)}>
                  <span dir="auto">{t.name}</span> <small className="which" dir="auto">{whichText(t, versions)}</small>
                </button>
                <Menu
                  label={`Actions for ${t.name}`}
                  items={[
                    { label: isFullPath(t.path ?? "") ? "Remove from list" : "Delete", icon: "trash", danger: true, run: () => onRemove(item) },
                  ]}
                />
              </div>
            );
          })}
        </details>
      ))}
    </div>
  );
}

/** Which trained thing a node holds. */
export function TrainedPicker({ node, store }: { node: ApiNode; store: WorkflowStore }) {
  const api = useApi();
  const { data, error, versions } = useTrained(store.pid);
  const queryClient = useQueryClient();
  const [problem, setProblem] = useState("");
  const value = String(node.params?.saved_id ?? "");
  const chosen = data?.find((t) => t.id === value);
  const keyOf = (t: Trained) => t.id ?? `${t.versions[0]} ${t.node}`;

  async function choose(key: string) {
    const next = data?.find((t) => keyOf(t) === key);
    if (!next) return;
    setProblem("");
    try {
      const id = next.id ?? (await api.takeTrained(store.pid, next.versions[0]!, next.node!)).id;
      // The card is called after what it holds, unless the user gave it a name.
      const named = node.gui_meta?.displayed_name && ![chosen?.name, "Trained"].includes(nodeTitle(node));
      // One from elsewhere does not come from the training that the flow was made from.
      const { source, ...params } = node.params ?? {};
      store.patch(node.id, {
        params: { ...params, ...(next.here && source ? { source } : {}), saved_id: id },
        ...(named ? {} : { displayed_name: next.name }),
      });
      if (!next.id) await queryClient.invalidateQueries({ queryKey: ["trained"] });
    } catch (e) {
      setProblem(errorText(e));
    }
  }

  return (
    <fieldset className="params" disabled={store.locked.has(node.id)}>
      <Section title="What was trained">
        <label className="field">
          Saved result
          <select value={value} onChange={(e) => void choose(e.target.value)}>
            <option value="" disabled>
              Choose…
            </option>
            {value && data && !chosen && <option value={value}>Deleted</option>}
            {/* A model cannot take the place of a preprocessor. */}
            {groupsOf((data ?? []).filter((t) => !chosen || t.port_type === chosen.port_type)).map(({ title, items }) => (
              <optgroup key={title} label={title}>
                {items.map((t) => (
                  <option key={keyOf(t)} value={keyOf(t)}>
                    {t.here ? `${whichText(t, versions)} · ${t.name}` : `${t.name} · ${whichText(t, versions)}`}
                  </option>
                ))}
              </optgroup>
            ))}
          </select>
          {chosen && <small dir="auto">{whichText(chosen, versions)}</small>}
        </label>
        {(problem || error) && (
          <p className="error" role="alert">
            {problem || errorText(error)}
          </p>
        )}
        {data?.length === 0 && <NothingTrained />}
      </Section>
    </fieldset>
  );
}

type SaveRequest = (columns: Column[], sample: Cell[]) => void;

/** What a program sends, with a sample to try the flow with. */
export function RequestTakes({ node, store }: { node: ApiNode; store: WorkflowStore }) {
  const { columns, sample } = requestOf(node.params);
  const image = imageOf(columns);
  const drafts = useRef<{ rows?: [Column[], Cell[]]; image?: [Column[], Cell[]] }>({});
  const kind = useRef<"image" | "rows">(image ? "image" : "rows");
  const generation = useRef(0);
  const save: SaveRequest = (columns, sample) => store.patch(node.id, { params: { ...node.params, columns, sample } });
  function switchTo(next: "rows" | "image") {
    generation.current++;
    drafts.current[kind.current] = [columns, sample];
    kind.current = next;
    const draft = drafts.current[next] ?? (next === "image" ? [[NEW_IMAGE], [null]] : [[], []]);
    save(...draft);
  }
  const imageGeneration = generation.current;
  return (
    <fieldset className="params inference-request" disabled={store.locked.has(node.id)}>
      <div className="segments" role="radiogroup" aria-label="What a program sends">
        <label>
          <input type="radio" name="takes" checked={!image} onChange={() => switchTo("rows")} />
          Table rows
        </label>
        <label>
          <input type="radio" name="takes" checked={!!image} onChange={() => switchTo("image")} />
          An image
        </label>
      </div>
      {image ? (
        <RequestImage flow={store.pid} column={image} sample={sample[0] ?? null} save={(columns, sample) => { if (kind.current === "image" && generation.current === imageGeneration) save(columns, sample); }} />
      ) : (
        <RequestColumns columns={columns} sample={sample} save={save} />
      )}
    </fieldset>
  );
}

function RequestImage(props: { flow: string; column: Column; sample: Cell; save: SaveRequest }) {
  const api = useApi();
  const { column, sample } = props;
  const [height, width, channels] = column.shape ?? NEW_IMAGE.shape!;
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const reshape = (shape: Column["shape"]) => props.save([{ ...column, shape }], [sample]);

  async function choose(file: File | undefined) {
    if (!file) return;
    setBusy(true);
    setError("");
    try {
      props.save([column], [await api.sampleImage(props.flow, file)]);
    } catch (e) {
      setError(errorText(e));
    }
    setBusy(false);
  }

  const side = (label: string, value: number, change: (value: number) => void) => (
    <label className="field">
      {label}
      <input
        key={value}
        type="number"
        min={8}
        max={1024}
        defaultValue={value}
        onBlur={(e) => {
          const next = Number(e.target.value);
          if (!Number.isInteger(next) || next < 8 || next > 1024) e.target.value = String(value);
          else if (next !== value) change(next);
        }}
        onKeyDown={(e) => e.key === "Enter" && e.currentTarget.blur()}
      />
    </label>
  );

  return (
    <Section title="Image" note={`${width} × ${height}`}>
      <p className="hint">
        A program can send any size. It is resized to this one, which must be the size that the model was trained with.
      </p>
      <div className="image-shape">
        {side("Width", width, (w) => reshape([height, w, channels]))}
        {side("Height", height, (h) => reshape([h, width, channels]))}
        <label className="field">
          Colours
          <select value={channels} onChange={(e) => reshape([height, width, Number(e.target.value)])}>
            <option value={3}>Colour</option>
            <option value={1}>Grey</option>
          </select>
        </label>
      </div>
      <label className="field">
        Sample
        <ImagePreview src={typeof sample === "string" ? `data:image/jpeg;base64,${sample}` : ""} />
        <input
          type="file"
          accept={IMAGE_FILES}
          disabled={busy}
          onChange={(e) => {
            void choose(e.target.files?.[0]);
            e.target.value = "";
          }}
        />
        <small>To try the flow with. A small copy of it is kept.</small>
      </label>
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
    </Section>
  );
}

export const IMAGE_FILES = ".jpg,.jpeg,.png,.bmp,.gif,.webp";

export const ImagePreview = ({ src }: { src: string }) => src && <img className="image-preview" src={src} alt="Chosen image" />;

/** The columns that a program sends, each with a value to try the flow with. */
function RequestColumns({ columns, sample, save }: { columns: Column[]; sample: Cell[]; save: SaveRequest }) {
  const [adding, setAdding] = useState("");
  const put = (at: number, column: Column, cell: Cell) =>
    save(columns.map((c, i) => (i === at ? column : c)), sample.map((v, i) => (i === at ? cell : v)));
  const fresh = newColumns(adding, columns);

  function add() {
    if (!fresh.length) return;
    save([...columns, ...fresh], [...sample, ...fresh.map(() => null)]);
    setAdding("");
  }

  return (
    <Section title="Columns" note={String(columns.length)}>
      <p className="hint">The same columns, in the same order, as the data that the model was trained with.</p>
      {columns.length > 0 && (
        <div className="request-columns">
          <span>Name</span>
          <span>Type</span>
          <span>Sample</span>
          {columns.map((column, i) => (
            <ColumnRow
              key={column.name}
              index={i}
              column={column}
              cell={sample[i]!}
              taken={columns.filter((c) => c !== column).map((c) => c.name)}
              onChange={(next, cell) => put(i, next, cell)}
              onRemove={() => save(columns.filter((_, at) => at !== i), sample.filter((_, at) => at !== i))}
            />
          ))}
        </div>
      )}
      <form
        className="add-columns"
        onSubmit={(e) => {
          e.preventDefault();
          add();
        }}
      >
        <label className="field">
          Add columns
          <input dir="auto" value={adding} placeholder="age, city, income" onChange={(e) => setAdding(e.target.value)} />
          <small>Several names can be separated by commas, such as the first line of a CSV file.</small>
        </label>
        <button className="button" disabled={!fresh.length}>
          {fresh.length > 1 ? `Add ${fresh.length} columns` : "Add"}
        </button>
      </form>
    </Section>
  );
}

/** What the user calls the classes that the model answers with. */
export function ClassNames({ node, store }: { node: ApiNode; store: WorkflowStore }) {
  const api = useApi();
  const names = (node.params?.names ?? {}) as Record<string, string>;
  const classes = Object.keys(names);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const save = (next: Record<string, string>) => store.patch(node.id, { params: { ...node.params, names: next } });

  async function find() {
    setBusy(true);
    setError("");
    try {
      await store.settled();
      const found = await api.inferenceClasses(store.pid);
      save(Object.fromEntries(Object.entries(found).map(([c, name]) => [c, names[c] || name])));
    } catch (e) {
      setError(errorText(e));
    }
    setBusy(false);
  }

  return (
    <fieldset className="params" disabled={store.locked.has(node.id)}>
      <Section title="Names of the classes" note={classes.length ? String(classes.length) : undefined}>
        <p className="hint">
          A model that classifies answers with a number, such as 0. The endpoint also sends the name of that class. The names come
          from the training data if it has them, and you can change them. Publish to use them.
        </p>
        {classes.length > 0 && (
          <div className="class-names">
            {classes.map((c) => (
              <label key={c}>
                <span dir="auto">{c}</span>
                <input
                  key={names[c]}
                  dir="auto"
                  placeholder="No name"
                  maxLength={100}
                  defaultValue={names[c]}
                  onBlur={(e) => {
                    const name = e.target.value.trim();
                    if (name !== names[c]) save({ ...names, [c]: name });
                  }}
                  onKeyDown={(e) => e.key === "Enter" && e.currentTarget.blur()}
                />
              </label>
            ))}
          </div>
        )}
        <button type="button" className="button" disabled={busy} onClick={() => void find()}>
          {busy ? "Opening the model…" : classes.length ? "Find the classes again" : "Find the classes"}
        </button>
        {error && (
          <p className="error" role="alert">
            {error}
          </p>
        )}
      </Section>
    </fieldset>
  );
}

export function columnNameError(name: string, taken: string[]): string {
  if (!name.trim()) return "Enter a column name.";
  if (taken.includes(name.trim())) return "This column name is already used.";
  return "";
}

function ColumnRow(props: {
  index: number;
  column: Column;
  cell: Cell;
  taken: string[];
  onChange: (column: Column, cell: Cell) => void;
  onRemove: () => void;
}) {
  const { column, cell } = props;
  const [error, setError] = useState("");
  const [nameError, setNameError] = useState("");
  const shown = cell === null ? "" : String(cell);
  return (
    <>
      <input
        key={`name ${column.name}`}
        aria-label={`Name of column ${props.index + 1}`}
        aria-invalid={!!nameError}
        title={column.name}
        dir="auto"
        defaultValue={column.name}
        onBlur={(e) => {
          const name = e.target.value.trim();
          const problem = columnNameError(name, props.taken);
          setNameError(problem);
          if (!problem && name !== column.name) props.onChange({ ...column, name }, cell);
        }}
        onKeyDown={(e) => e.key === "Enter" && e.currentTarget.blur()}
      />
      <select
        aria-label={`Type of ${column.name}`}
        value={column.type}
        onChange={(e) => {
          const type = e.target.value as Column["type"];
          // The sample goes along if the new type can have it.
          const number = shown.trim() === "" || !Number.isFinite(Number(shown)) ? null : Number(shown);
          setError("");
          props.onChange({ ...column, type }, type === "number" ? number : shown || null);
        }}
      >
        <option value="number">Number</option>
        <option value="text">Text</option>
      </select>
      <input
        key={`sample ${column.type} ${shown}`}
        aria-label={`Sample of ${column.name}`}
        aria-invalid={!!error}
        dir="auto"
        inputMode={column.type === "number" ? "decimal" : undefined}
        placeholder="Missing"
        defaultValue={shown}
        onBlur={(e) => {
          try {
            const next = parseCell(e.target.value, column.type);
            setError("");
            if (next !== cell) props.onChange(column, next);
          } catch (problem) {
            setError((problem as Error).message);
          }
        }}
        onKeyDown={(e) => e.key === "Enter" && e.currentTarget.blur()}
      />
      <button type="button" className="icon-button" aria-label={`Remove ${column.name}`} title="Remove" onClick={props.onRemove}>
        <svg viewBox="0 0 16 16" aria-hidden="true">
          <path d="M4 4l8 8M12 4l-8 8" />
        </svg>
      </button>
      {(nameError || error) && <small className="error" role="alert">{nameError || error}</small>}
    </>
  );
}
