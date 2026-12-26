import { type QueryClient, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router";
import { type CutConnection, type LostParams } from "../api";
import { useApi } from "../where";
import { portLabel } from "../graph";
import { errorText, FormDialog, useToast } from "../ui";

/** Workflows that are not on the screen may have changed: ask for them again when they are opened. */
export function refreshWorkflows(queryClient: QueryClient) {
  for (const key of ["nodes", "results", "project-nodes", "subflow-uses", "saved"]) {
    void queryClient.invalidateQueries({ queryKey: [key] });
  }
}

/** Which connections a version has no place for. */
export function CutList({ cut }: { cut: CutConnection[] }) {
  if (!cut.length) return null;
  return (
    <div className="todo-text">
      {cut.length === 1 ? "This connection will be cut:" : "These connections will be cut:"}
      <ul className="publish-list">
        {cut.map((c, i) => (
          <li key={i}>
            <bdi>{c.source}</bdi> to <bdi>{c.target}</bdi>
          </li>
        ))}
      </ul>
    </div>
  );
}

/** Settings changed where a subflow is used, which a version has no place for. */
export function LostList({ lost }: { lost: LostParams[] }) {
  if (!lost.length) return null;
  return (
    <div className="todo-text">
      Changed settings will be lost, as their nodes are not in it:
      <ul className="publish-list">
        {lost.map((l, i) => (
          <li key={i}>
            <bdi>{l.node}</bdi>: {l.params.map(portLabel).join(", ")}
          </li>
        ))}
      </ul>
    </div>
  );
}

/** On a subflow's page: where it is used, and moving all of those to the latest version. */
export function SubflowUses({ id }: { id: string }) {
  const api = useApi();
  const [open, setOpen] = useState(false);
  const uses = useQuery({ queryKey: ["subflow-uses", id], queryFn: () => api.subflowUses(id), staleTime: 0 });
  if (!uses.data?.length) return null;
  return (
    <>
      <button className="button quiet" onClick={() => setOpen(true)}>
        Used in {uses.data.length}
      </button>
      {open && <UsesDialog id={id} onClose={() => setOpen(false)} />}
    </>
  );
}

function UsesDialog({ id, onClose }: { id: string; onClose: () => void }) {
  const api = useApi();
  const queryClient = useQueryClient();
  const toast = useToast();
  const uses = useQuery({ queryKey: ["subflow-uses", id], queryFn: () => api.subflowUses(id), staleTime: 0 });
  const subflows = useQuery({ queryKey: ["subflows"], queryFn: api.subflows });
  const latest = subflows.data?.find((f) => f.id === id)?.version?.number ?? 0;
  const list = uses.data ?? [];
  const behind = list.filter((u) => u.version < latest);
  const ready = behind.some((u) => !u.running);
  return (
    <FormDialog
      title="Where this subflow is used"
      submit={`Update everywhere to version ${latest}`}
      blocked={!ready || uses.isFetching}
      onClose={onClose}
      onSubmit={async () => {
        const { updated, running } = await api.updateSubflowUses(id, latest);
        refreshWorkflows(queryClient);
        const done = `Updated ${updated} ${updated === 1 ? "place" : "places"}`;
        toast(running.length ? `${done}. Left as they are, because they are running: ${running.join(", ")}` : done);
      }}
    >
      {uses.error && (
        <p className="error" role="alert">
          {errorText(uses.error)}
        </p>
      )}
      <ul className="uses">
        {list.map((u) => (
          <li key={u.node_id}>
            <div>
              <Link to={`/projects/${u.project_id}/${u.workflow_id}`} dir="auto">
                {u.project} / {u.workflow}
              </Link>
              <small>
                version {u.version}
                {u.running && ", running"}
              </small>
            </div>
            {u.version < latest && <CutList cut={u.cut} />}
            {u.version < latest && <LostList lost={u.lost} />}
          </li>
        ))}
      </ul>
      <p className="hint">
        {behind.length ? "Nodes that did not change keep their results, and settings that were changed there stay." : "Every place uses the latest version."}
      </p>
    </FormDialog>
  );
}
