import { useQuery, useQueryClient } from "@tanstack/react-query";
import { type ReactNode, useState } from "react";
import { type Api, ApiError, type Level, type Place, type Saved } from "../api";
import { useApi } from "../where";
import { carries, isFullPath, portLabel } from "../graph";
import { errorText, FormDialog, Menu, saveBlob, timeAgo, useToast } from "../ui";
import { dragged, type NewNode } from "./dnd";

export const LEVELS: Record<Level, string> = {
  workflow: "This workflow",
  project: "This project",
  user: "All projects",
};
const ORDER = Object.keys(LEVELS) as Level[];

/** What a workflow can use, or without one, what belongs anywhere in the project. */
export const savedQuery = (api: Api, pid: string, wid = "") => ({
  queryKey: ["saved", pid, wid],
  queryFn: () => api.saved(pid, wid),
});

export function LevelField(props: {
  levels?: Level[];
  name?: string;
  label?: string;
  initial?: Level;
  /** With `onChange`, what is chosen now. Otherwise the form reads it. */
  value?: Level;
  onChange?: (level: Level) => void;
}) {
  const { onChange } = props;
  return (
    <label className="field">
      {props.label ?? "Use it in"}
      <select
        name={props.name ?? "level"}
        defaultValue={props.initial}
        {...(onChange ? { value: props.value, onChange: (e) => onChange(e.target.value as Level) } : {})}
      >
        {(props.levels ?? ORDER).map((level) => (
          <option key={level} value={level}>
            {LEVELS[level]}
          </option>
        ))}
      </select>
    </label>
  );
}

/** With `onChange`, what is typed now. Otherwise the form reads it. */
export function NameField({ value, onChange }: { value: string; onChange?: (name: string) => void }) {
  return (
    <label className="field">
      Name
      <input
        name="name"
        dir="auto"
        required
        maxLength={255}
        pattern=".*\S.*"
        autoFocus
        {...(onChange ? { value, onChange: (e) => onChange(e.target.value) } : { defaultValue: value })}
      />
    </label>
  );
}

/** Everything saved that this workflow can use, by level. Adding one makes a Loader that reads it. */
export function SavedTab(props: {
  pid: string;
  wid: string;
  isSubflow: boolean;
  onAdd: (item: NewNode) => void;
  onRemove: (item: NewNode) => void;
}) {
  const api = useApi();
  const { pid, wid, onAdd, onRemove } = props;
  const subflows = useQuery({ queryKey: ["subflows"], queryFn: api.subflows, enabled: !props.isSubflow });
  const published = props.isSubflow ? [] : (subflows.data ?? []).filter((f) => f.version);
  const saved = useQuery(savedQuery(api, pid, wid));
  const queryClient = useQueryClient();
  const toast = useToast();
  const [dialog, setDialog] = useState<{ kind: "move" | "copy"; item: Saved } | null>(null);
  const refresh = async () => {
    void queryClient.invalidateQueries({ queryKey: ["nodes"] }); // moving one also sets it in its Saver
    await queryClient.invalidateQueries({ queryKey: ["saved"] });
  };
  const here = { project_id: pid, workflow_id: wid };

  async function download(item: Saved) {
    try {
      saveBlob(await api.downloadSaved(item.id), `${item.name}.${item.format}`);
    } catch (e) {
      toast(errorText(e), { tone: "bad" });
    }
  }

  return (
    <div className="palette-body">
      {saved.error && <p className="error">{errorText(saved.error)}</p>}
      {subflows.error && <p className="error">{errorText(subflows.error)}</p>}
      {published.length > 0 && (
        <details open>
          <summary>
            Subflows <small>{published.length}</small>
          </summary>
          {published.map((f) => {
            const item: NewNode = { kind: "subflow", id: f.id, name: f.name };
            return (
              <div className="palette-row" key={f.id}>
                <button
                  className={`palette-item ${carries(f.version!.outputs[0]?.type ?? "data")}`}
                  title={f.description || undefined}
                  onClick={() => onAdd(item)}
                  {...dragged(item)}
                >
                  <span dir="auto">{f.name}</span> <small>version {f.version!.number}</small>
                </button>
                <Menu label={`Actions for ${f.name}`} items={[{ label: "Delete", icon: "trash", danger: true, run: () => onRemove(item) }]} />
              </div>
            );
          })}
        </details>
      )}
      {!props.isSubflow && (
        <p className="hint">
          To make a subflow from nodes of this workflow, press Select nodes at the
          bottom right of the canvas, drag around them, then choose Save as subflow.
        </p>
      )}
      {saved.data?.length === 0 && !published.length && (
        <p className="hint">
          Nothing saved yet. Connect a Saver, or run a node, select it and choose “Save result”. You can then
          use the result again without running the node.
        </p>
      )}
      {ORDER.map((level) => {
        const items = (saved.data ?? []).filter((s) => s.level === level);
        if (!items.length) return null;
        return (
          <details key={level} open>
            <summary>
              {LEVELS[level]} <small>{items.length}</small>
            </summary>
            {items.map((s) => {
              const item: NewNode = { kind: "saved", id: s.id, name: s.name, outputs: s.outputs };
              const outside = isFullPath(s.path ?? "");
              return (
                <div className="palette-row" key={s.id}>
                  <button
                    className={`palette-item ${carries(s.port_type ?? s.kind)}`}
                    title={s.description || (outside ? s.path! : undefined)}
                    onClick={() => onAdd(item)}
                    {...dragged(item)}
                  >
                    <span dir="auto">{s.name}</span> <small>{timeAgo(s.saved_at)}</small>
                    {s.outputs && <small className="updates">{s.outputs.map((p) => portLabel(p.name)).join(", ")}</small>}
                    {s.updates && <small className="updates">Updates on every run</small>}
                  </button>
                  <Menu
                    label={`Actions for ${s.name}`}
                    items={[
                      { label: "Move to…", icon: "projects", run: () => setDialog({ kind: "move", item: s }) },
                      { label: "Make a copy…", icon: "copy", run: () => setDialog({ kind: "copy", item: s }) },
                      { label: `Download .${s.format}`, icon: "download", run: () => void download(s) },
                      {
                        label: outside ? "Remove from list" : "Delete",
                        icon: "trash",
                        danger: true,
                        run: () => onRemove(item),
                      },
                    ]}
                  />
                </div>
              );
            })}
          </details>
        );
      })}
      {dialog && (
        <PlaceDialog
          item={dialog.item}
          copying={dialog.kind === "copy"}
          here={here}
          onClose={() => setDialog(null)}
          onDone={refresh}
        />
      )}
    </div>
  );
}

/** Move a saved result to another level, or copy it there: the way out when others use it. */
function PlaceDialog(props: {
  item: Saved;
  copying: boolean;
  here: Omit<Place, "level">;
  onClose: () => void;
  onDone: () => Promise<unknown>;
}) {
  const api = useApi();
  const { item, here } = props;
  const [refused, setRefused] = useState(false);
  const copying = props.copying || refused;
  return (
    <FormDialog
      title={copying ? `Copy ${item.name}` : `Move ${item.name}`}
      submit={copying ? "Make a copy" : "Move"}
      onClose={props.onClose}
      onSubmit={async ({ level, name = "" }) => {
        const place = { ...here, level: level as Level };
        try {
          await (copying ? api.copySaved(item.id, place, name.trim()) : api.moveSaved(item.id, place));
        } catch (e) {
          if (!copying && e instanceof ApiError && e.status === 409) setRefused(true);
          throw e;
        }
        await props.onDone();
      }}
    >
      {refused && <p>Make a copy there instead. The original stays where it is.</p>}
      {copying && <NameField value={`${item.name} copy`} />}
      <LevelField
        levels={props.copying ? ORDER : ORDER.filter((l) => l !== item.level)}
        initial={props.copying ? item.level : undefined}
      />
    </FormDialog>
  );
}

export const placeNames = (places: Saved["used_in"]) =>
  [...new Set(places.map((u) => (u.workflow ? `${u.project} / ${u.workflow}` : u.project)))].join(", ");

/**
 * What happens to the nodes saved in a workflow or project that is being deleted. They go with
 * it, unless the user clears the checkbox and says how far up to move them.
 */
export function useSavedFate(pid: string, wid?: string, ofSubflow = false) {
  const api = useApi();
  const list = useQuery({ ...savedQuery(api, pid, wid), staleTime: 0 });
  const ofHere = (all: Saved[]) => all.filter((s) => (wid ? s.level === "workflow" : s.level !== "user"));
  const items = ofHere(list.data ?? []);
  const [deleting, setDeleting] = useState(true);
  const others = items.flatMap((s) => s.used_in).filter((u) => (wid ? u.workflow_id !== wid : u.project_id !== pid));
  const answering = others.filter((u) => u.kind === "inference");
  const lost = others.filter((u) => u.kind !== "inference");
  const fields: ReactNode = items.length > 0 && (
    <>
      <label className="field check">
        <input type="checkbox" checked={deleting} onChange={(e) => setDeleting(e.target.checked)} />
        Also delete {items.length === 1 ? "its saved result" : `its ${items.length} saved results`}
      </label>
      <p className="hint" dir="auto">
        {items.map((s) => s.name).join(", ")}
      </p>
      {deleting && answering.length > 0 && (
        <p className="hint">
          Used for inference in <span dir="auto">{[...new Set(answering.map((u) => u.project))].join(", ")}</span>, so what
          is used there is kept, for all projects.
        </p>
      )}
      {deleting && lost.length > 0 && (
        <p className={ofSubflow ? "hint" : "todo-text"}>
          Also used in <span dir="auto">{placeNames(lost)}</span>,{" "}
          {ofSubflow
            ? "so what is used there is kept, for all projects."
            : "which will fail the next time it runs them."}
        </p>
      )}
      {!deleting && <LevelField name="keep" label={items.length === 1 ? "Move it to" : "Move them to"} levels={wid ? ["project", "user"] : ["user"]} />}
    </>
  );
  return {
    fields,
    /** The level to keep them at, or undefined to delete them. */
    async keep(values: Record<string, string>): Promise<Level | undefined> {
      // The list can be on its way, as syncing asks for it again: wait for it, whatever it takes.
      const now = await list.refetch({ cancelRefetch: false, throwOnError: true });
      // Never delete what the user has not been told about.
      const told = new Set(items.map((s) => s.id));
      if (ofHere(now.data ?? []).some((s) => !told.has(s.id))) {
        throw new Error("There are saved results here too. Choose what happens to them, then delete.");
      }
      return deleting ? undefined : (values.keep as Level);
    },
  };
}
