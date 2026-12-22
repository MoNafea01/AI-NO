import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useNavigate } from "react-router";
import { api, type FlowSource, type FlowVersion, type Snapshot } from "../api";
import { ProjectFields } from "../Projects";
import { FormDialog, useToast } from "../ui";

export const versionName = (v: Pick<FlowVersion, "number">) => `Version ${v.number}`;
export const snapshotName = (s: Pick<Snapshot, "label" | "version">) => s.label || `Version ${s.version}`;

/** Makes another flow of this one, and opens it. Without `source`, the user chooses what to copy. */
export function CopyFlow(props: {
  flow: { id: string; name: string; description: string | null };
  source?: FlowSource;
  /** What `source` is called. */
  from?: string;
  onClose: () => void;
}) {
  const { flow, source } = props;
  const queryClient = useQueryClient();
  const navigate = useNavigate();
  const toast = useToast();
  return (
    <FormDialog
      title={props.from ? `Make a flow from ${props.from}` : `Copy ${flow.name}`}
      submit="Make a copy"
      onClose={props.onClose}
      onSubmit={async ({ name = "", description = "", source: chosen }) => {
        const made = await api.copyFlow(flow.id, name.trim(), description, source ?? JSON.parse(chosen || "{}"));
        void queryClient.invalidateQueries({ queryKey: ["flows"] });
        toast(made.version ? `${made.name} is ready to use` : `Made ${made.name}. Publish it to use it in a workflow`);
        navigate(`/projects/${made.id}`);
      }}
    >
      <p>The copy is a flow of its own. Changing one doesn't change the other.</p>
      {!source && <SourceField id={flow.id} />}
      <ProjectFields project={{ name: `${flow.name} copy`, description: flow.description }} />
    </FormDialog>
  );
}

function SourceField({ id }: { id: string }) {
  const details = useQuery({ queryKey: ["flow", id], queryFn: () => api.flow(id), staleTime: 0 });
  const saved = useQuery({
    queryKey: ["flow-snapshots", id],
    queryFn: async () => (await Promise.all((await api.workflows(id)).map((w) => api.snapshots(id, w.id)))).flat(),
    staleTime: 0,
  });
  const versions = details.data?.versions ?? [];
  const snapshots = saved.data ?? [];
  if (!versions.length && !snapshots.length) return null;
  return (
    <label className="field">
      What to copy
      <select name="source">
        <option value="{}">As it is now</option>
        {versions.length > 0 && (
          <optgroup label="Published versions">
            {versions.map((v) => (
              <option key={v.number} value={JSON.stringify({ version: v.number })}>
                {versionName(v)}
                {v.note && `: ${v.note}`}
              </option>
            ))}
          </optgroup>
        )}
        {snapshots.length > 0 && (
          <optgroup label="Saved in its history">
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
