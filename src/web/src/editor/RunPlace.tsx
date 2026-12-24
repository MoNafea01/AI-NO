import { useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { api, type Project, type RunPlace } from "../api";
import { useSync, useSyncOf } from "../Sync";
import { FormDialog, Menu, sizeText } from "../ui";
import type { WorkflowStore } from "./useWorkflow";

const WORDS: Record<RunPlace, string> = { here: "This computer", there: "Server" };

/** Where the workflows of a project run. It is remembered for each project; without a choice they run here. */
export function useRunPlace(pid: string) {
  const key = `aino-run-place-${pid}`;
  const [chosen, setChosen] = useState<RunPlace>(() => (localStorage.getItem(key) === "there" ? "there" : "here"));
  const canChoose = useSync()?.server_runs ?? false;
  const synced = useSyncOf(pid) !== undefined;
  const choose = (place: RunPlace) => {
    localStorage.setItem(key, place);
    setChosen(place);
  };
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
        label={`Runs on: ${WORDS[place]}`}
        text={`${WORDS[place]} ▾`}
        head={
          <>
            <strong>Runs on: {WORDS[place]}</strong>
            <small className="hint">Each place keeps its own results.</small>
          </>
        }
        items={[
          {
            label: other === "there" ? "Run on the server" : "Run on this computer",
            run: () => (other === "there" && !synced ? setAsking(true) : choose(other)),
          },
        ]}
      />
      {asking && (
        <FormDialog
          title="Sync this project first"
          submit="Sync and use the server"
          onClose={() => setAsking(false)}
          onSubmit={async () => {
            queryClient.setQueryData(["sync"], await api.switchSync(project.id, true));
            choose("there");
          }}
        >
          <p>
            The server can only run what it has. Syncing puts <strong dir="auto">{project.name}</strong> in your account, without its data
            files.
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
      title={files.length === 1 ? "Send this file to the server?" : `Send these ${files.length} files to the server?`}
      submit="Send and run"
      onClose={store.stopAsking}
      onSubmit={store.sendAndStart}
    >
      <p>The server needs the data that this workflow reads. It stays in this project there.</p>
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
