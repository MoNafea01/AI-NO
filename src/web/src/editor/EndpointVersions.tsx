import { Icon } from "../icons";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { useNavigate } from "react-router";
import { type Endpoint, type InferenceCopied, type InferenceVersion } from "../api";
import { useApi, useFlowPlace } from "../where";
import { errorText, FormDialog, timeAgo, useToast } from "../ui";
import { scoreText, seenText } from "../golden";
import { KeyDialog } from "./Endpoint";
import { NameField } from "./Saved";
import type { WorkflowStore } from "./useWorkflow";

/** What was published: which version answers, and what can be done with the others. */
export function EndpointVersions({ id, name, endpoint, store }: { id: string; name: string; endpoint: Endpoint; store: WorkflowStore }) {
  const api = useApi();
  const { path } = useFlowPlace();
  const queryClient = useQueryClient();
  const navigate = useNavigate();
  const toast = useToast();
  const [busy, setBusy] = useState(false);
  const [copying, setCopying] = useState<InferenceVersion>();
  const [copied, setCopied] = useState<InferenceCopied>();
  const [deleting, setDeleting] = useState<InferenceVersion>();
  const { data, error } = useQuery({
    queryKey: ["inference-versions", id],
    queryFn: () => api.inferenceVersions(id),
    staleTime: 0,
  });

  // One after another: each can open a large model.
  const [untriable, setUntriable] = useState<number[]>([]);
  const next = data?.find((v) => v.untried && !untriable.includes(v.number))?.number;
  useEffect(() => {
    if (next === undefined) return;
    api.tryInferenceVersion(id, next).then(
      (made) =>
        queryClient.setQueryData<InferenceVersion[]>(["inference-versions", id], (now) =>
          now?.map((v) => (v.number === next ? made : v)),
        ),
      (e: unknown) => {
        setUntriable((now) => [...now, next]);
        toast(errorText(e), { tone: "bad" });
      },
    );
  }, [id, next, queryClient, toast]);

  async function open(version: number) {
    setBusy(true);
    if (await store.openVersion(version)) void navigate(`${path}/${id}`);
    else setBusy(false);
  }

  async function use(version: number) {
    setBusy(true);
    try {
      queryClient.setQueryData(["endpoint", id], await api.updateEndpoint(id, { version }));
      toast(endpoint.running ? `Version ${version} answers from now on` : `Version ${version} answers when you start the endpoint`);
    } catch (e) {
      toast(errorText(e), { tone: "bad" });
    }
    setBusy(false);
  }

  return (
    <section>
      <h2>Versions</h2>
      <p className="hint">
        Any of them can answer at this address, with the same key. The canvas stays as it is.
        {data?.some((v) => v.score) && " The scores are with the examples you have now."}
      </p>
      {error && (
        <p className="error" role="alert">
          {errorText(error)}
        </p>
      )}
      <ul className="history-list">
        {data?.map((v) => {
          const current = v.number === endpoint.version;
          return (
            <li key={v.number} aria-current={current || undefined}>
              <div>
                <span>
                  Version {v.number}
                  {current && <span className="run-word completed"> In use</span>}
                </span>
                {v.note && <small dir="auto">{v.note}</small>}
                <small dir="auto">
                  Uses {v.trained.join(", ")}.{" "}
                  {v.takes_image ? "Takes an image" : v.columns.length === 1 ? "1 column" : `${v.columns.length} columns`}.
                </small>
                {v.score && <strong>{scoreText(v.score)}</strong>}
                {v.score && <small>{seenText(v.seen, v.score.total)}.</small>}
                {v.unseen && (
                  <small>
                    With the {v.unseen.total} that no version is known to be trained on: {scoreText(v.unseen)}.
                  </small>
                )}
                {v.untried && !untriable.includes(v.number) && <small>Trying it with your examples…</small>}
                {v.problem && <small>It could not be tried with your examples. {v.problem}</small>}
                <small>{timeAgo(v.created_at)}</small>
              </div>
              <div className="snapshot-actions">
                {!current && (
                  <button className="button" disabled={busy} onClick={() => void use(v.number)}>
                    Use this version
                  </button>
                )}
                <button className="button quiet" disabled={busy || store.running} onClick={() => void open(v.number)}>
                  Open on the canvas
                </button>
                <button className="button quiet" onClick={() => setCopying(v)}>
                  <Icon name="copy" />
                  Copy to a new flow
                </button>
                {!(current && endpoint.running) && (
                  <button className="button danger" onClick={() => setDeleting(v)}>
                    <Icon name="trash" />
                    Delete
                  </button>
                )}
              </div>
            </li>
          );
        })}
      </ul>
      {copying && (
        <FormDialog
          title={`Copy version ${copying.number} to a new flow`}
          submit="Copy"
          onClose={() => setCopying(undefined)}
          onSubmit={async ({ name: called = "" }) => {
            const made = await api.copyInferenceVersion(id, copying.number, called.trim());
            void queryClient.invalidateQueries({ queryKey: ["inference"] });
            setCopied(made);
          }}
        >
          <NameField value={`${name} v${copying.number}`} />
          <p>
            The new flow is published with an address and a key of its own, so both can answer at the same time. This one
            doesn't change.
          </p>
        </FormDialog>
      )}
      {copied?.key && (
        <KeyDialog
          title="Copied to a new flow"
          endpoint={copied.endpoint ?? undefined}
          secret={copied.key}
          onClose={() => navigate(`${path}/${copied.id}?tab=endpoint`)}
        />
      )}
      {deleting && (
        <FormDialog
          title={`Delete version ${deleting.number}?`}
          submit="Delete version"
          danger
          onClose={() => setDeleting(undefined)}
          onSubmit={async () => {
            await api.deleteInferenceVersion(id, deleting.number);
            void queryClient.invalidateQueries({ queryKey: ["inference"] });
            void queryClient.invalidateQueries({ queryKey: ["endpoint", id] });
            void queryClient.invalidateQueries({ queryKey: ["trained"] });
            await queryClient.invalidateQueries({ queryKey: ["inference-versions", id] });
          }}
        >
          <p>
            Its copy of what was trained is deleted too. The canvas and the other versions stay as they are. This can't be
            undone.
          </p>
        </FormDialog>
      )}
    </section>
  );
}
