import { Icon } from "../icons";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { type InferencePublished } from "../api";
import { useApi } from "../where";
import { errorText, FormDialog, useToast } from "../ui";
import { KeyDialog } from "./Endpoint";
import { TriedSummary } from "./Examples";
import type { WorkflowStore } from "./useWorkflow";

/** Keeps the inference flow as it is now under the next number. */
export function PublishInference({ id, store }: { id: string; store: WorkflowStore }) {
  const [open, setOpen] = useState(false);
  const [first, setFirst] = useState<InferencePublished>();
  return (
    <>
      <button
        className="button"
        disabled={store.running || store.starting || store.saveState === "failed"}
        aria-disabled={store.invalid || undefined}
        onClick={async () => {
          if (await store.ready()) setOpen(true);
        }}
      >
        <Icon name="publish" />
        Publish
      </button>
      {open && <PublishDialog id={id} store={store} onFirst={setFirst} onClose={() => setOpen(false)} />}
      {first?.key && (
        <KeyDialog
          title={`Published version ${first.number}`}
          endpoint={first.endpoint ?? undefined}
          secret={first.key}
          onClose={() => setFirst(undefined)}
        />
      )}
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
  const api = useApi();
  const queryClient = useQueryClient();
  const toast = useToast();
  // Asked again each time it opens: the answer is about what is drawn now.
  const { data, error } = useQuery({
    queryKey: ["inference-check", id],
    queryFn: () => api.checkInference(id),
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
      blocked={!ready || store.running || store.invalid || store.saveState !== "saved"}
      onClose={onClose}
      onSubmit={async ({ note = "" }) => {
        if (!ready || store.running || !(await store.ready())) throw new Error("Check your changes before publishing.");
        const made = await api.publishInference(id, note, warnings.length > 0);
        void queryClient.invalidateQueries({ queryKey: ["inference"] });
        void queryClient.invalidateQueries({ queryKey: ["inference-versions", id] });
        void queryClient.invalidateQueries({ queryKey: ["trained"] });
        void queryClient.invalidateQueries({ queryKey: ["endpoint", id] });
        void queryClient.invalidateQueries({ queryKey: ["tried", id] });
        if (made.key) onFirst(made);
        else toast(`Published version ${made.number}`);
      }}
    >
      {error && (
        <p className="error" role="alert">
          {errorText(error)}
        </p>
      )}
      {!data && !error && <p className="hint">Trying the flow…</p>}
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
      {ready && data.tried?.now && <TriedSummary id={id} tried={data.tried} next={data.next_version} />}
      {ready && (
        <>
          <p>
            A version never changes and has its own copy of what was trained. You can go on editing the flow and publish
            the next one when it's ready.
          </p>
          <label className="field">
            What changed <small>Optional</small>
            {/* With a warning the dialog stays at the top, so that it is read first. */}
            <textarea name="note" dir="auto" rows={2} maxLength={2000} autoFocus={!warnings.length} />
          </label>
        </>
      )}
    </FormDialog>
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
