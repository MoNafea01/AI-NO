import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { api, type ApiNode, type Trained } from "../api";
import { carries, type Cell, type Column, newColumns, nodeTitle, parseCell, requestOf } from "../graph";
import { errorText } from "../ui";
import { dragged, type NewNode } from "./dnd";
import { Section } from "./Section";
import type { WorkflowStore } from "./useWorkflow";

// Something may have been saved in another flow since the last look.
export const trainedQuery = { queryKey: ["trained"], queryFn: api.trained, staleTime: 0 };

const GROUPS: [Trained["port_type"], string][] = [
  ["fitted_model", "Models"],
  ["fitted_preprocessor", "Preprocessors"],
];
const placeOf = (t: Trained) => t.project ?? "All projects";

function NothingTrained() {
  return (
    <p className="hint">
      Nothing trained is saved yet. In a project, run the workflow, select the node that fitted the model or the
      preprocessor, and choose Save result.
    </p>
  );
}

/** What was trained in any project. Adding one makes a node that holds it. */
export function TrainedTab({ onAdd }: { onAdd: (item: NewNode) => void }) {
  const { data, error } = useQuery(trainedQuery);
  return (
    <div className="palette-body">
      {error && <p className="error">{errorText(error)}</p>}
      {data?.length === 0 && <NothingTrained />}
      {GROUPS.map(([type, title]) => {
        const items = (data ?? []).filter((t) => t.port_type === type);
        if (!items.length) return null;
        return (
          <details key={type} open>
            <summary>
              {title} <small>{items.length}</small>
            </summary>
            {items.map((t) => {
              const item: NewNode = { kind: "trained", id: t.id, name: t.name };
              return (
                <button
                  key={t.id}
                  className={`palette-item ${carries(type)}`}
                  onClick={() => onAdd(item)}
                  {...dragged(item)}
                >
                  <span dir="auto">{t.name}</span> <small dir="auto">{placeOf(t)}</small>
                </button>
              );
            })}
          </details>
        );
      })}
    </div>
  );
}

/** Which trained thing a node holds. */
export function TrainedPicker({ node, store }: { node: ApiNode; store: WorkflowStore }) {
  const { data, error } = useQuery(trainedQuery);
  const value = String(node.params?.saved_id ?? "");
  const chosen = data?.find((t) => t.id === value);

  function choose(id: string) {
    const next = data?.find((t) => t.id === id);
    if (!next) return;
    // The card is called after what it holds, unless the user gave it a name.
    const named = node.gui_meta?.displayed_name && ![chosen?.name, "Trained"].includes(nodeTitle(node));
    // It no longer comes from the training that the flow was made from.
    const { source: _source, ...params } = node.params ?? {};
    store.patch(node.id, { params: { ...params, saved_id: id }, ...(named ? {} : { displayed_name: next.name }) });
  }

  return (
    <fieldset className="params" disabled={store.locked.has(node.id)}>
      <Section title="What was trained">
        <label className="field">
          Saved result
          <select value={value} onChange={(e) => choose(e.target.value)}>
            <option value="" disabled>
              Choose…
            </option>
            {value && data && !chosen && <option value={value}>Deleted</option>}
            {GROUPS.map(([type, title]) => {
              const items = (data ?? []).filter((t) => t.port_type === type);
              return (
                items.length > 0 && (
                  <optgroup key={type} label={title}>
                    {items.map((t) => (
                      <option key={t.id} value={t.id}>
                        {t.name} ({placeOf(t)})
                      </option>
                    ))}
                  </optgroup>
                )
              );
            })}
          </select>
        </label>
        {error && <p className="error">{errorText(error)}</p>}
        {data?.length === 0 && <NothingTrained />}
      </Section>
    </fieldset>
  );
}

/** The columns that a program sends, each with a value to try the flow with. */
export function RequestColumns({ node, store }: { node: ApiNode; store: WorkflowStore }) {
  const { columns, sample } = requestOf(node.params);
  const [adding, setAdding] = useState("");
  const save = (columns: Column[], sample: Cell[]) =>
    store.patch(node.id, { params: { ...node.params, columns, sample } });
  const put = (at: number, column: Column, cell: Cell) =>
    save(columns.map((c, i) => (i === at ? column : c)), sample.map((v, i) => (i === at ? cell : v)));
  const fresh = newColumns(adding, columns);

  function add() {
    if (!fresh.length) return;
    save([...columns, ...fresh], [...sample, ...fresh.map(() => null)]);
    setAdding("");
  }

  return (
    <fieldset className="params" disabled={store.locked.has(node.id)}>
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
    </fieldset>
  );
}

/** What the user calls the classes that the model answers with. */
export function ClassNames({ node, store }: { node: ApiNode; store: WorkflowStore }) {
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
      save(Object.fromEntries(found.map((c) => [c, names[c] ?? ""])));
    } catch (e) {
      setError(errorText(e));
    }
    setBusy(false);
  }

  return (
    <fieldset className="params" disabled={store.locked.has(node.id)}>
      <Section title="Names of the classes" note={classes.length ? String(classes.length) : undefined}>
        <p className="hint">
          A model that classifies answers with a class, such as 0. Give each class a name, and the endpoint sends that too.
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

function ColumnRow(props: {
  column: Column;
  cell: Cell;
  taken: string[];
  onChange: (column: Column, cell: Cell) => void;
  onRemove: () => void;
}) {
  const { column, cell } = props;
  const [error, setError] = useState("");
  const shown = cell === null ? "" : String(cell);
  return (
    <>
      <input
        key={`name ${column.name}`}
        aria-label="Column name"
        title={column.name}
        dir="auto"
        defaultValue={column.name}
        onBlur={(e) => {
          const name = e.target.value.trim();
          if (name && name !== column.name && !props.taken.includes(name)) props.onChange({ ...column, name }, cell);
          else e.target.value = column.name;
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
      {error && <small className="error">{error}</small>}
    </>
  );
}
