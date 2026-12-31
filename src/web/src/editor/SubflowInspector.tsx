import { msg } from "../i18n";
import { Icon } from "../icons";
import { useQuery } from "@tanstack/react-query";
import { type ReactNode, useState } from "react";
import { Link } from "react-router";
import { useAccount } from "../App";
import { type ApiNode, type Component } from "../api";
import { useApi } from "../where";
import { componentOf, subflowParts, nodeTitle, outdated, portLabel, sameParam } from "../graph";
import { errorText, FormDialog, useToast } from "../ui";
import { CutList, LostList } from "./SubflowUses";
import { OutputView, Params, paramsOf, TitleInput } from "./Inspector";
import { WORDS } from "./NodeCard";
import type { WorkflowStore } from "./useWorkflow";

/** A subflow used in this workflow: what it gave, how each of its nodes did, and the ways to change it. */
export function SubflowInspector(props: {
  node: ApiNode;
  store: WorkflowStore;
  components: Map<string, Component>;
  onDuplicate: () => void;
}) {
  const api = useApi();
  const { node, store } = props;
  const { canRun } = useAccount();
  const [unpacking, setUnpacking] = useState(false);
  const [updating, setUpdating] = useState(false);
  const toast = useToast();
  const subflows = useQuery({ queryKey: ["subflows"], queryFn: api.subflows });
  const { inputs, outputs, steps } = subflowParts(store.nodes ?? []).get(node.id)!;
  const old = outdated(store.nodes ?? []);
  const title = nodeTitle(node);
  const subflowId = String(node.params?.subflow_id);
  const original = subflows.data?.find((f) => f.id === subflowId);
  const version = Number(node.params?.version);
  const latest = original?.version?.number ?? 0;
  const used = useQuery({
    queryKey: ["subflow-version", subflowId, version],
    queryFn: () => api.subflowVersion(subflowId, version),
    staleTime: Infinity, // a version never changes
  });
  // Its files can have other names here.
  const files = (node.params?.files ?? {}) as Record<string, string>;
  const originals = new Map(
    used.data?.nodes.map((n) => [n.id, files[n.id] ? { ...n.params, dataset_path: files[n.id] } : n.params]),
  );
  const open = inputs.filter((n) => !n.in_ports?.Value).map((n) => portLabel(nodeTitle(n)));

  return (
    <aside className="inspector" aria-label={msg.subflowInspector.selectedSubflow}>
      <header>
        <TitleInput title={title} onChange={(name) => store.patch(node.id, { displayed_name: name })} />
        <small dir="auto">
          {original && original.name !== title ? msg.subflowInspector.version(original.name) : msg.subflowInspector.subflowVersion}
          {version}
        </small>
        {original?.description && <p dir="auto">{original.description}</p>}
      </header>

      <div className="subflow-actions">
        {original && (
          <Link className="button" to={`/subflows/${subflowId}`}>
            <svg viewBox="0 0 16 16" aria-hidden="true">
              <path d="M6.5 3H3v10h10V9.5M9 3h4v4M13 3 7.5 8.5" />
            </svg>
            <span>
              {msg.subflowInspector.openTheSubflow}
              <small>{msg.subflowInspector.changeItForEvery}</small>
            </span>
          </Link>
        )}
        <button className="button" disabled={store.running} onClick={() => setUnpacking(true)}>
          <svg viewBox="0 0 16 16" aria-hidden="true">
            <path d="m3 13 .7-3L10.5 3.2l2.3 2.3L6 12.3zM9 4.7 11.3 7" />
          </svg>
          <span>
            {msg.subflowInspector.editInThisWorkflow}
            <small>{msg.subflowInspector.turnItIntoOrdinary}</small>
          </span>
        </button>
      </div>

      {latest > version && (
        <div className="subflow-update">
          <p>
            <strong>{msg.subflowInspector.versionIsAvailable(latest)}</strong> {msg.subflowInspector.thisWorkflowStaysOn(version)}
          </p>
          <button className="button primary" disabled={store.running} onClick={() => setUpdating(true)}>
            {msg.subflowInspector.useVersion(latest)}
          </button>
        </div>
      )}

      {open.length > 0 && (
        <p className="todo-text" dir="auto">
          {msg.subflowInspector.needsDragACable(open.join(", "))}
        </p>
      )}

      <section>
        <h3>{msg.subflowInspector.nodesInIt}</h3>
        <p className="hint">{msg.subflowInspector.changeTheirSettingsFor}</p>
        <ul className="subflow-steps">
          {steps.map((n) => {
            const error = n.status === "failed" || n.status === "skipped" ? store.results.get(n.id)?.error : null;
            const component = componentOf(props.components, n);
            const theirs = originals.get(n.origin_id ?? "");
            const changed = theirs
              ? [...new Set([...Object.keys(theirs), ...Object.keys(n.params ?? {})])].filter(
                  (name) => name !== "outputs" && !sameParam(n.params?.[name], theirs[name]),
                ).length
              : 0;
            const words = (
              <>
                <span dir="auto">{nodeTitle(n)}</span>
                <small>
                  {changed > 0 && <span className="changed-mark">{msg.subflowInspector.changedHere(changed)}</span>}
                  {n.status === "completed" && old.has(n.id) ? msg.subflowInspector.changedRunAgain : WORDS[n.status]}
                </small>
              </>
            );
            return (
              <li key={n.id}>
                {paramsOf(component).length ? (
                  <Step words={words}>
                    <Params node={n} component={component} store={store} originals={theirs} plain />
                  </Step>
                ) : (
                  <div>{words}</div>
                )}
                {error && (
                  <p className="error" dir="auto">
                    {error}
                  </p>
                )}
              </li>
            );
          })}
        </ul>
      </section>

      {outputs.some((n) => store.results.get(n.id)?.outputs.length) && (
        <section>
          <h3>{msg.subflowInspector.result}</h3>
          {outputs.map((n) => {
            const result = store.results.get(n.id);
            return result?.outputs.map((o) => (
              <div key={`${n.id}/${o.item ?? ""}`} className={n.status === "completed" && !old.has(n.id) ? undefined : "old-result"}>
                <OutputView output={o} name={o.item === undefined ? nodeTitle(n) : `${nodeTitle(n)} ${o.item + 1}`} />
              </div>
            ));
          })}
        </section>
      )}

      <footer>
        {canRun && (
          <button
            className="button"
            disabled={store.running || store.starting}
            title={msg.subflowInspector.runsWhatThisNeeds}
            onClick={() => void store.start([node.id])}
          >
            <Icon name="play" />
            {msg.subflowInspector.runFromHere}
          </button>
        )}
        <button className="button quiet" onClick={props.onDuplicate}>
          <Icon name="copy" />
          {msg.subflowInspector.duplicate}
        </button>
        <button className="button quiet danger-text" disabled={store.locked.has(node.id)} onClick={() => store.remove([node.id])}>
          <Icon name="trash" />
          {msg.subflowInspector.deleteText}
        </button>
      </footer>

      {updating && <UpdateDialog node={node} store={store} onClose={() => setUpdating(false)} />}
      {unpacking && (
        <FormDialog
          title={msg.subflowInspector.editInThisWorkflow2(title)}
          submit={msg.subflowInspector.editHere}
          onClose={() => setUnpacking(false)}
          onSubmit={async () => {
            await store.settled();
            await api.unpackSubflow(node.id);
            await store.reload();
            toast(msg.subflowInspector.theNodesOfAre(title));
          }}
        >
          <p>
            {msg.subflowInspector.itsNodesBecomeOrdinary}
          </p>
        </FormDialog>
      )}
    </aside>
  );
}

/** A node of the subflow, which opens to its settings. */
function Step({ words, children }: { words: ReactNode; children: ReactNode }) {
  const [open, setOpen] = useState(false);
  return (
    <details open={open} onToggle={(e) => e.target === e.currentTarget && setOpen(e.currentTarget.open)}>
      <summary>{words}</summary>
      {open && <div className="step-params">{children}</div>}
    </details>
  );
}

function UpdateDialog({ node, store, onClose }: { node: ApiNode; store: WorkflowStore; onClose: () => void }) {
  const api = useApi();
  const toast = useToast();
  // Asked each time it opens: the answer is about the connections of now.
  const update = useQuery({
    queryKey: ["subflow-update", node.id],
    queryFn: async () => {
      await store.settled();
      return api.subflowUpdate(node.id);
    },
    gcTime: 0,
    refetchOnWindowFocus: false,
  });
  const { data } = update;
  const notes = (data?.notes ?? []).filter((v) => v.note);
  return (
    <FormDialog
      title={data ? msg.subflowInspector.useVersionHere(data.version) : msg.subflowInspector.useTheNewVersion}
      submit={data?.cut.length ? msg.subflowInspector.useItAndCut(data.cut.length === 1 ? msg.subflowInspector.theConnection : msg.subflowInspector.theConnections) : msg.subflowInspector.useIt}
      blocked={!data}
      onClose={onClose}
      onSubmit={async () => {
        await api.updateSubflow(node.id, data!.version);
        await store.reload();
        toast(msg.subflowInspector.nowUsesVersion(nodeTitle(node), data!.version));
      }}
    >
      {update.error && (
        <p className="error" role="alert">
          {errorText(update.error)}
        </p>
      )}
      {!data && !update.error && <p className="hint">{msg.subflowInspector.comparingTheVersions}</p>}
      {data && <p>{msg.subflowInspector.nodesThatDidNot}</p>}
      {notes.length > 0 && (
        <ul className="publish-list">
          {notes.map((v) => (
            <li key={v.number} dir="auto">
              {msg.subflowInspector.version2(v.number, v.note)}
            </li>
          ))}
        </ul>
      )}
      {data && <CutList cut={data.cut} />}
      {data && <LostList lost={data.lost} />}
    </FormDialog>
  );
}
