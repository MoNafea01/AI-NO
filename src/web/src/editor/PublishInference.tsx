import { msg } from "../i18n";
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
        {msg.publishInference.publish}
      </button>
      {open && <PublishDialog id={id} store={store} onFirst={setFirst} onClose={() => setOpen(false)} />}
      {first?.key && (
        <KeyDialog
          title={msg.publishInference.publishedVersion(first.number)}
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
      title={data ? (data.changed ? msg.publishInference.publishVersion(data.next_version) : msg.publishInference.theLatestVersionIs) : msg.publishInference.publish}
      submit={warnings.length ? msg.publishInference.publishAnyway : msg.publishInference.publish}
      blocked={!ready || store.running || store.invalid || store.saveState !== "saved"}
      onClose={onClose}
      onSubmit={async ({ note = "" }) => {
        if (!ready || store.running || !(await store.ready())) throw new Error(msg.publishInference.checkYourChangesBefore);
        const made = await api.publishInference(id, note, warnings.length > 0);
        void queryClient.invalidateQueries({ queryKey: ["inference"] });
        void queryClient.invalidateQueries({ queryKey: ["inference-versions", id] });
        void queryClient.invalidateQueries({ queryKey: ["trained"] });
        void queryClient.invalidateQueries({ queryKey: ["endpoint", id] });
        void queryClient.invalidateQueries({ queryKey: ["tried", id] });
        if (made.key) onFirst(made);
        else toast(msg.publishInference.publishedVersion(made.number));
      }}
    >
      {error && (
        <p className="error" role="alert">
          {errorText(error)}
        </p>
      )}
      {!data && !error && <p className="hint">{msg.publishInference.tryingTheFlow}</p>}
      {data && !data.changed && <p>{msg.publishInference.nothingHasChangedSince}</p>}
      {!!data?.problems.length && (
        <div role="alert">
          <p>{msg.publishInference.putThisRightFirst}</p>
          <List of={data.problems} />
        </div>
      )}
      {warnings.length > 0 && (
        <div className="todo-text" role="alert">
          <p>{msg.publishInference.theAnswersMayBe}</p>
          <List of={warnings} />
        </div>
      )}
      {ready && data.tried?.now && <TriedSummary id={id} tried={data.tried} next={data.next_version} />}
      {ready && (
        <>
          <p>
            {msg.publishInference.aVersionNeverChanges}
          </p>
          <label className="field">
            {msg.publishInference.whatChanged} <small>{msg.publishInference.optional}</small>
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
