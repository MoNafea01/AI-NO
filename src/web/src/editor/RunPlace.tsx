import { msg } from "../i18n";
import { useQueryClient } from "@tanstack/react-query";
import { useCallback, useState, useSyncExternalStore } from "react";
import { api, type Project, type RunPlace } from "../api";
import { useSync, useSyncOf } from "../Sync";
import { FormDialog, Menu, sizeText } from "../ui";
import type { WorkflowStore } from "./useWorkflow";

const WORDS: Record<RunPlace, string> = { get here() { return msg.runPlace.thisComputer; }, get there() { return msg.runPlace.server; } };

const keyOf = (pid: string) => `aino-run-place-${pid}`;
const MOVED = "aino-run-place";
const remembered = new Map<string, RunPlace>();
export const placeOf = (pid: string): RunPlace => {
  if (remembered.has(pid)) return remembered.get(pid)!;
  try { return localStorage.getItem(keyOf(pid)) === "there" ? "there" : "here"; }
  catch { return "here"; }
};
export function choosePlace(pid: string, place: RunPlace) {
  remembered.set(pid, place);
  try { localStorage.setItem(keyOf(pid), place); } catch { /* Keep the choice in memory. */ }
  window.dispatchEvent(new Event(MOVED));
}

/** Where the workflows of a project run. It is remembered for each project; without a choice they run here. */
export function useRunPlace(pid: string) {
  const chosen = useSyncExternalStore(
    useCallback((changed: () => void) => {
      window.addEventListener(MOVED, changed);
      return () => window.removeEventListener(MOVED, changed);
    }, []),
    () => placeOf(pid),
  );
  const canChoose = useSync()?.server_runs ?? false;
  const synced = useSyncOf(pid) !== undefined;
  const choose = (place: RunPlace) => choosePlace(pid, place);
  const place: RunPlace = canChoose && synced ? chosen : "here";
  return { place, canChoose, synced, choose };
}

/** Beside the Run button, when the server of this account runs workflows too. */
export function RunPlaceMenu({ project, value }: { project: Project; value: ReturnType<typeof useRunPlace> }) {
  const { place, canChoose, synced, choose } = value;
  const [asking, setAsking] = useState(false);
  const queryClient = useQueryClient();
  if (!canChoose) return null;
  const other: RunPlace = place === "here" ? "there" : "here";
  return (
    <>
      <Menu
        label={msg.runPlace.runsOn(WORDS[place])}
        text={`${WORDS[place]} ▾`}
        head={
          <>
            <strong>{msg.runPlace.runsOn(WORDS[place])}</strong>
            <small className="hint">{msg.runPlace.eachPlaceKeepsIts}</small>
          </>
        }
        items={[
          {
            label: other === "there" ? msg.runPlace.runOnTheServer : msg.runPlace.runOnThisComputer,
            run: () => (other === "there" && !synced ? setAsking(true) : choose(other)),
          },
        ]}
      />
      {asking && (
        <FormDialog
          title={msg.runPlace.syncThisProjectFirst}
          submit={msg.runPlace.syncAndUseThe}
          onClose={() => setAsking(false)}
          onSubmit={async () => {
            queryClient.setQueryData(["sync"], await api.switchSync(project.id, true));
            choose("there");
          }}
        >
          <p>
            {msg.runPlace.theServerCanOnly} <strong dir="auto">{project.name}</strong> {msg.runPlace.inYourAccountWithout}
          </p>
        </FormDialog>
      )}
    </>
  );
}

/** Asked before the user's data leaves the computer. */
export function SendFiles({ store }: { store: WorkflowStore }) {
  if (!store.asking) return null;
  const { files } = store.asking;
  return (
    <FormDialog
      title={files.length === 1 ? msg.runPlace.sendThisFileTo : msg.runPlace.sendTheseFilesTo(files.length)}
      submit={msg.runPlace.sendAndRun}
      onClose={store.stopAsking}
      onSubmit={store.sendAndStart}
    >
      <p>{msg.runPlace.theServerNeedsThe}</p>
      <ul className="file-list">
        {files.map((f) => (
          <li key={f.name}>
            <span dir="auto">{f.name}</span> <small className="hint">{sizeText(f.size)}</small>
          </li>
        ))}
      </ul>
    </FormDialog>
  );
}
