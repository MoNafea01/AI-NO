import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { api, type InferencePublished } from "../api";
import { errorText, FormDialog, useToast } from "../ui";
import type { WorkflowStore } from "./useWorkflow";

/** Keeps the inference flow as it is now under the next number. */
export function PublishInference({ id, store }: { id: string; store: WorkflowStore }) {
  const [open, setOpen] = useState(false);
  const [first, setFirst] = useState<InferencePublished>();
  return (
    <>
      <button className="button" disabled={store.running} onClick={() => setOpen(true)}>
        Publish
      </button>
      {open && <PublishDialog id={id} store={store} onFirst={setFirst} onClose={() => setOpen(false)} />}
      {first && <KeyDialog made={first} onClose={() => setFirst(undefined)} />}
    </>
  );
}

function PublishDialog({
  id,
  store,
  onFirst,
  onClose,
}: {
  id: string;
  store: WorkflowStore;
  /** The first version makes the endpoint, whose key is only shown now. */
  onFirst: (made: InferencePublished) => void;
  onClose: () => void;
}) {
  const queryClient = useQueryClient();
  const toast = useToast();
  // Asked again each time it opens: the answer is about what is drawn now.
  const { data, error } = useQuery({
    queryKey: ["inference-check", id],
    queryFn: async () => {
      await store.settled();
      return api.checkInference(id);
    },
    gcTime: 0,
    retry: false,
    refetchOnWindowFocus: false,
  });
  const ready = !!data?.changed && !data.problems.length;
  const warnings = ready ? data.warnings : [];

  return (
    <FormDialog
      title={data ? (data.changed ? `Publish version ${data.next_version}` : "The latest version is up to date") : "Publish"}
      submit={warnings.length ? "Publish anyway" : "Publish"}
      blocked={!ready}
      onClose={onClose}
      onSubmit={async ({ note = "" }) => {
        const made = await api.publishInference(id, note, warnings.length > 0);
        void queryClient.invalidateQueries({ queryKey: ["inference"] });
        void queryClient.invalidateQueries({ queryKey: ["inference-versions", id] });
        if (made.key) onFirst(made);
        else toast(`Published version ${made.number}`);
      }}
    >
      {error && (
        <p className="error" role="alert">
          {errorText(error)}
        </p>
      )}
      {!data && !error && <p className="hint">Trying the flow with its sample row…</p>}
      {data && !data.changed && <p>Nothing has changed since it was published.</p>}
      {!!data?.problems.length && (
        <div role="alert">
          <p>Put this right first:</p>
          <List of={data.problems} />
        </div>
      )}
      {warnings.length > 0 && (
        <div className="todo-text" role="alert">
          <p>The answers may be wrong:</p>
          <List of={warnings} />
        </div>
      )}
      {ready && (
        <>
          <p>
            A version never changes and has its own copy of what was trained. You can go on editing the flow and publish
            the next one when it's ready.
          </p>
          <label className="field">
            What changed <small>Optional</small>
            <textarea name="note" dir="auto" rows={2} maxLength={2000} autoFocus />
          </label>
        </>
      )}
    </FormDialog>
  );
}

function KeyDialog({ made, onClose }: { made: InferencePublished; onClose: () => void }) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => ref.current?.showModal(), []);
  return (
    <dialog ref={ref} className="dialog" aria-labelledby="key-title" onClose={onClose}>
      <h2 id="key-title">Published version {made.number}</h2>
      <p>Programs on this computer can now ask this flow for answers, while AI-NO is open.</p>
      <Copied label="Address" value={window.location.origin + made.endpoint!.path} />
      <Copied label="Key" value={made.key!} />
      <p className="todo-text">Copy the key now. It is not shown again.</p>
      <div className="dialog-actions">
        <button className="button primary" onClick={onClose}>
          Done
        </button>
      </div>
    </dialog>
  );
}

function Copied({ label, value }: { label: string; value: string }) {
  const input = useRef<HTMLInputElement>(null);
  const [copied, setCopied] = useState(false);
  async function copy() {
    input.current!.select();
    try {
      await navigator.clipboard.writeText(value);
      setCopied(true);
    } catch {
      // It is selected, so Ctrl+C copies it.
    }
  }
  return (
    <label className="field">
      {label}
      <span className="copied">
        <input ref={input} readOnly value={value} onFocus={(e) => e.target.select()} />
        <button type="button" className="button" aria-label={`Copy ${label.toLowerCase()}`} onClick={copy}>
          {copied ? "Copied" : "Copy"}
        </button>
      </span>
    </label>
  );
}

const List = ({ of }: { of: string[] }) => (
  <ul className="publish-list">
    {of.map((text) => (
      <li key={text} dir="auto">
        {text}
      </li>
    ))}
  </ul>
);
