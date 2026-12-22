import { type QueryClient, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router";
import { api, type CutConnection } from "../api";
import { errorText, FormDialog, useToast } from "../ui";

/** Workflows that are not on the screen may have changed: ask for them again when they are opened. */
export function refreshWorkflows(queryClient: QueryClient) {
  for (const key of ["nodes", "results", "project-nodes", "flow-uses", "saved"]) {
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

/** On a flow's page: where it is used, and moving all of those to the latest version. */
export function FlowUses({ id }: { id: string }) {
  const [open, setOpen] = useState(false);
  const uses = useQuery({ queryKey: ["flow-uses", id], queryFn: () => api.flowUses(id), staleTime: 0 });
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
  const queryClient = useQueryClient();
  const toast = useToast();
  const uses = useQuery({ queryKey: ["flow-uses", id], queryFn: () => api.flowUses(id), staleTime: 0 });
  const flows = useQuery({ queryKey: ["flows"], queryFn: api.flows });
  const latest = flows.data?.find((f) => f.id === id)?.version?.number ?? 0;
  const list = uses.data ?? [];
  const behind = list.filter((u) => u.version < latest);
  const ready = behind.some((u) => !u.running);
  return (
    <FormDialog
      title="Where this flow is used"
      submit={`Update everywhere to version ${latest}`}
      blocked={!ready || uses.isFetching}
      onClose={onClose}
      onSubmit={async () => {
        const { updated, running } = await api.updateFlowUses(id, latest);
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
          </li>
        ))}
      </ul>
      <p className="hint">
        {behind.length ? "Nodes that did not change keep their results." : "Every place uses the latest version."}
      </p>
    </FormDialog>
  );
}
