import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { useNavigate } from "react-router";
import { api, type Endpoint, type InferenceCopied, type InferenceVersion } from "../api";
import { errorText, FormDialog, timeAgo, useToast } from "../ui";
import { scoreText } from "../golden";
import { KeyDialog } from "./Endpoint";
import { NameField } from "./Saved";

/** What was published: which version answers, and what can be done with the others. */
export function EndpointVersions({ id, name, endpoint }: { id: string; name: string; endpoint: Endpoint }) {
  const queryClient = useQueryClient();
  const navigate = useNavigate();
  const toast = useToast();
  const [busy, setBusy] = useState(false);
  const [copying, setCopying] = useState<InferenceVersion>();
  const [copied, setCopied] = useState<InferenceCopied>();
  const [deleting, setDeleting] = useState<InferenceVersion>();
  const { data, error } = useQuery({ queryKey: ["inference-versions", id], queryFn: () => api.inferenceVersions(id) });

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
      <p className="hint">Any of them can answer at this address, with the same key. The canvas stays as it is.</p>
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
                {v.score && <small>{scoreText(v.score)} when it was published</small>}
                <small>{timeAgo(v.created_at)}</small>
              </div>
              <div className="snapshot-actions">
                {!current && (
                  <button className="button" disabled={busy} onClick={() => void use(v.number)}>
                    Use this version
                  </button>
                )}
                <button className="button quiet" onClick={() => setCopying(v)}>
                  Copy to a new flow
                </button>
                {!(current && endpoint.running) && (
                  <button className="button danger" onClick={() => setDeleting(v)}>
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
          address={copied.endpoint?.path}
          secret={copied.key}
          onClose={() => navigate(`/inference/${copied.id}?tab=endpoint`)}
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
