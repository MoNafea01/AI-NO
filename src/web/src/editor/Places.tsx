import { msg } from "../i18n";
import { useQuery } from "@tanstack/react-query";
import { useEffect, useId, useRef, useState } from "react";
import { type Folder, type Level, type PortDef } from "../api";
import { useApi } from "../where";
import { useAccount } from "../App";
import { isFullPath, kindOfFile, kindOfSaved, SAVED_FILES } from "../graph";
import { errorText, useToast } from "../ui";
import { LEVELS, savedQuery } from "./Saved";

const baseName = (path: string) => path.split(/[\\/]/).pop()!.replace(/\.(pth|joblib|csv|npz|json|zip)$/i, "");
const join = (folder: string, name: string) =>
  folder.replace(/[\\/]+$/, "") + (folder.includes("\\") ? "\\" : "/") + name;

export function folderReady(input: string, here: Folder | undefined, loaded: Folder | undefined, fetching: boolean, error: unknown) {
  return !!here && loaded === here && !fetching && !error && input.trim() === here.path;
}

export function savedResultLabel(pending: boolean, failed: boolean) {
  return pending ? msg.places.loadingSavedResults : failed ? msg.places.couldNotLoadSaved : msg.places.savedResultUnavailable;
}

/** Where a Saver writes. On a server there is one place, so there is nothing to choose. */
export function SavePlace({ value, onChange }: { value: string; onChange: (value: string) => void }) {
  const { isLocal } = useAccount();
  const [browsing, setBrowsing] = useState(false);
  if (!isLocal) {
    return (
      <p className="hint field">
        {msg.places.listedInTheSaved}
      </p>
    );
  }
  return (
    <div className="field">
      {msg.places.saveIn}
      <div className="place">
        <input key={value} aria-label={msg.places.folderToSaveIn} dir="ltr" defaultValue={value} placeholder={msg.places.withAiNosOwn}
          onBlur={(e) => e.target.value.trim() !== value && onChange(e.target.value.trim())}
          onKeyDown={(e) => e.key === "Enter" && e.currentTarget.blur()}
        />
        <button type="button" className="button" onClick={() => setBrowsing(true)}>
          {msg.places.browse}
        </button>
      </div>
      <small>
        {isFullPath(value) ? msg.places.aFolderOnThis : msg.places.chooseAFolderOn}
      </small>
      {browsing && (
        <FolderDialog start={isFullPath(value) ? value : ""} onPick={onChange} onClose={() => setBrowsing(false)} />
      )}
    </div>
  );
}

/** What a Loader reads: a saved result this workflow can use, or in the local edition any saved file. */
export function SavedPicker(props: {
  pid: string;
  wid: string;
  /** The id of a saved result, or the path of a file. */
  value: string;
  /** The outputs it shows, if it gives several. */
  outputs: PortDef[];
  onChange: (id: string, path: string, outputs: PortDef[] | null, kind?: string) => void;
}) {
  const api = useApi();
  const { value, onChange } = props;
  const toast = useToast();
  const { isLocal } = useAccount();
  const [browsing, setBrowsing] = useState(false);
  const saved = useQuery(savedQuery(api, props.pid, props.wid));
  const items = saved.data ?? [];
  const savedLabel = savedResultLabel(saved.isPending, saved.isError);
  const chosen = items.find((s) => s.id === value || (isFullPath(value) && s.path === value));
  const isPath = /[\\/]/.test(value);
  const choose = (id: string) => {
    const item = items.find((s) => s.id === id);
    onChange(id, "", item?.outputs ?? null, item && kindOfSaved(item));
  };
  async function open(path: string) {
    try {
      onChange("", path, /\.zip$/i.test(path) ? await api.outputsIn(path) : null, kindOfFile(path));
    } catch (e) {
      toast(errorText(e), { tone: "bad" });
    }
  }
  const keys = (ports: PortDef[]) => ports.map((p) => `${p.key} ${p.type}`).join();
  // It was saved again under the same name, with other outputs.
  const changed = chosen && chosen.id === value && keys(chosen.outputs ?? []) !== keys(props.outputs);
  return (
    <div className="field">
      {msg.places.savedResult}
      <div className="place">
        <select aria-label={msg.places.savedResult} value={chosen?.id ?? value} onChange={(e) => choose(e.target.value)}>
          <option value="">{msg.places.choose}</option>
          {value && !chosen && <option value={value}>{isPath ? baseName(value) : savedLabel}</option>}
          {(Object.keys(LEVELS) as Level[]).map((level) => {
            const here = items.filter((s) => s.level === level);
            return here.length > 0 && (
              <optgroup key={level} label={LEVELS[level]}>
                {here.map((s) => (
                  <option key={s.id} value={s.id}>
                    {s.name}
                    {s.updates && msg.places.updatesOnEveryRun}
                  </option>
                ))}
              </optgroup>
            );
          })}
        </select>
        {isLocal && (
          <button type="button" className="button" onClick={() => setBrowsing(true)}>
            {msg.places.browse}
          </button>
        )}
      </div>
      {saved.isError && <small className="error" role="alert">{errorText(saved.error)}</small>}
      <small className="saved-to">{isPath ? value : value ? chosen?.description : msg.places.savedResultsOfThis}</small>
      {changed && (
        <small>
          {msg.places.itWasSavedAgain}{" "}
          <button type="button" className="link" onClick={() => choose(chosen.id)}>
            {msg.places.showThem}
          </button>
        </small>
      )}
      {browsing && (
        <FolderDialog
          file
          start={isFullPath(value) ? value.replace(/[\\/][^\\/]*$/, "") : ""}
          onPick={(path) => void open(path)}
          onClose={() => setBrowsing(false)}
        />
      )}
    </div>
  );
}

/** Walks through this computer's folders, to pick one of them or a saved file. */
function FolderDialog(props: { file?: boolean; start: string; onPick: (path: string) => void; onClose: () => void }) {
  const api = useApi();
  const ref = useRef<HTMLDialogElement>(null);
  const titleId = useId();
  const [path, setPath] = useState(props.start);
  const [input, setInput] = useState(props.start);
  const navigate = (next: string) => { setInput(next); setPath(next); };
  useEffect(() => ref.current?.showModal(), []);
  const folder = useQuery({
    queryKey: ["folder", path, props.file],
    queryFn: () => api.folder(path, props.file ? SAVED_FILES.join() : ""),
    retry: false,
    staleTime: 0,
  });
  // After a wrong path, stay in the last folder that could be opened.
  const [here, setHere] = useState<Folder>();
  if (folder.data && folder.data !== here) setHere(folder.data);
  useEffect(() => {
    if (folder.data && input.trim() === path) setInput(folder.data.path);
  }, [folder.data, path]);
  const ready = folderReady(input, here, folder.data, folder.isFetching, folder.error);
  const pick = (chosen: string) => {
    props.onPick(chosen);
    props.onClose();
  };

  return (
    <dialog ref={ref} className="dialog folders" aria-labelledby={titleId} onClose={props.onClose}>
      <h2 id={titleId}>{props.file ? msg.places.chooseASavedFile : msg.places.chooseAFolder}</h2>
      <input
        aria-label={msg.places.path}
        dir="ltr"
        value={input}
        onChange={(e) => setInput(e.target.value)}
        onKeyDown={(e) => e.key === "Enter" && navigate(e.currentTarget.value.trim())}
      />
      <div className="folder-places">
        {(here?.places ?? [""]).map((place, i) => (
          <button type="button" className="button" key={place} onClick={() => navigate(place)}>
            {i === 0 ? msg.places.home : place}
          </button>
        ))}
      </div>
      {folder.error && (
        <p className="error" role="alert">
          {errorText(folder.error)}
        </p>
      )}
      <div className="folder-list" key={`list ${here?.path}`}>
        {here?.parent && (
          <button type="button" onClick={() => navigate(here.parent!)}>
            <svg viewBox="0 0 20 20" aria-hidden="true">
              <path d="M10 16V4M5 9l5-5 5 5" />
            </svg>
            {msg.places.upOneFolder}
          </button>
        )}
        {here?.folders.map((name) => (
          <button type="button" key={name} onClick={() => navigate(join(here.path, name))}>
            <svg viewBox="0 0 20 20" aria-hidden="true">
              <path d="M2.5 5.5h5l2 2h8v8.500h-15z" />
            </svg>
            <span dir="auto">{name}</span>
          </button>
        ))}
        {here?.files.map((name) => (
          <button type="button" key={name} disabled={!ready} onClick={() => pick(join(here.path, name))}>
            <svg viewBox="0 0 20 20" aria-hidden="true">
              <path d="M5 2.500h7l3.500 3.500v11.500H5zM12 2.500V6h3.500" />
            </svg>
            <strong dir="auto">{name}</strong>
          </button>
        ))}
        {props.file && here && !here.files.length && <p className="hint">{msg.places.noSavedFilesIn(SAVED_FILES.map((f) => `.${f}`).join(", "))}</p>}
      </div>
      <div className="dialog-actions">
        <button type="button" className="button quiet" onClick={props.onClose}>
          {msg.places.cancel}
        </button>
        {!props.file && (
          <button
            type="button"
            className="button primary"
            disabled={!ready}
            onClick={() => { if (ready) pick(here!.path); }}
          >
            {msg.places.saveHere}
          </button>
        )}
      </div>
    </dialog>
  );
}
