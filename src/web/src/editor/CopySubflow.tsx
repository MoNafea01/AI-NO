import { msg } from "../i18n";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useNavigate } from "react-router";
import { type SubflowSource, type SubflowVersion, type Snapshot } from "../api";
import { useApi } from "../where";
import { ProjectFields } from "../Projects";
import { FormDialog, useToast } from "../ui";

export const versionName = (v: Pick<SubflowVersion, "number">) => msg.copySubflow.version(v.number);
export const snapshotName = (s: Pick<Snapshot, "label" | "version">) => s.label || msg.copySubflow.version(s.version);

/** Makes another subflow of this one, and opens it. Without `source`, the user chooses what to copy. */
export function CopySubflow(props: {
  subflow: { id: string; name: string; description: string | null };
  source?: SubflowSource;
  /** What `source` is called. */
  from?: string;
  onClose: () => void;
}) {
  const api = useApi();
  const { subflow, source } = props;
  const queryClient = useQueryClient();
  const navigate = useNavigate();
  const toast = useToast();
  return (
    <FormDialog
      title={props.from ? msg.copySubflow.makeASubflowFrom(props.from) : msg.copySubflow.copy(subflow.name)}
      submit={msg.copySubflow.makeACopy}
      onClose={props.onClose}
      onSubmit={async ({ name = "", description = "", source: chosen }) => {
        const made = await api.copySubflow(subflow.id, name.trim(), description, source ?? JSON.parse(chosen || "{}"));
        void queryClient.invalidateQueries({ queryKey: ["subflows"] });
        toast(made.version ? msg.copySubflow.isReadyToUse(made.name) : msg.copySubflow.madePublishItTo(made.name));
        navigate(`/subflows/${made.id}`);
      }}
    >
      <p>{msg.copySubflow.theCopyIsA}</p>
      {!source && <SourceField id={subflow.id} />}
      <ProjectFields project={{ name: msg.copySubflow.copy2(subflow.name), description: subflow.description }} />
    </FormDialog>
  );
}

function SourceField({ id }: { id: string }) {
  const api = useApi();
  const details = useQuery({ queryKey: ["subflow", id], queryFn: () => api.subflow(id), staleTime: 0 });
  const saved = useQuery({
    queryKey: ["subflow-snapshots", id],
    queryFn: async () => (await Promise.all((await api.workflows(id)).map((w) => api.snapshots(id, w.id)))).flat(),
    staleTime: 0,
  });
  const versions = details.data?.versions ?? [];
  const snapshots = saved.data ?? [];
  if (!versions.length && !snapshots.length) return null;
  return (
    <label className="field">
      {msg.copySubflow.whatToCopy}
      <select name="source">
        <option value="{}">{msg.copySubflow.asItIsNow}</option>
        {versions.length > 0 && (
          <optgroup label={msg.copySubflow.publishedVersions}>
            {versions.map((v) => (
              <option key={v.number} value={JSON.stringify({ version: v.number })}>
                {versionName(v)}
                {v.note && `: ${v.note}`}
              </option>
            ))}
          </optgroup>
        )}
        {snapshots.length > 0 && (
          <optgroup label={msg.copySubflow.savedInItsHistory}>
            {snapshots.map((s) => (
              <option key={s.id} value={JSON.stringify({ snapshot_id: s.id })}>
                {snapshotName(s)}
              </option>
            ))}
          </optgroup>
        )}
      </select>
    </label>
  );
}
