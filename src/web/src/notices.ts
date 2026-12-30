/** What is said about the runs of all projects: pure functions over them. */

import { msg } from "./i18n";
import { isActive, type RecentRun, type RunPlace } from "./api";
import { doing, formatValue } from "./graph";

export type Notice = RecentRun & { place: RunPlace };
/** Until when the runs of each place were seen, by the clock of that place, and later ones that were seen too. */
export interface Seen {
  here: string;
  there: string;
  ids: string[];
}

export const addressOf = (run: RecentRun) =>
  run.kind === "subflow" ? `/subflows/${run.project_id}` : `/projects/${run.project_id}/${run.workflow_id}`;

const after = (a: string | null, b: string) => !!a && (!b || new Date(a) > new Date(b));

export const isNew = (run: Notice, seen: Seen) =>
  !isActive(run.status) && after(run.finished_at, seen[run.place]) && !seen.ids.includes(run.id);

/** Everything that has ended is seen now. */
export function allSeen(runs: Notice[], seen: Seen): Seen {
  const last = (place: RunPlace) =>
    runs.reduce((at, r) => (r.place === place && after(r.finished_at, at) ? r.finished_at! : at), seen[place]);
  return { here: last("here"), there: last("there"), ids: [] };
}

export const wentWrong = (run: RecentRun) => run.status === "failed" || run.status === "completed_with_errors";

/** The first line of what went wrong. */
const reason = (error: string | null) => (error ?? "").split("\n")[0]!.replace(/^Error:\s*/, "");

/** How a run ended, or what it is doing. */
export function saysOf(run: RecentRun): string {
  if (run.status === "pending") return msg.notices.waitingForItsTurn;
  if (run.status === "cancelling") return msg.notices.stopping;
  if (run.status === "running") return [run.node, doing(run.progress)].filter(Boolean).join(": ") || msg.notices.running;
  if (run.status === "cancelled") return msg.notices.stopped;
  if (wentWrong(run)) {
    const more = run.failed > 1 ? msg.notices.andMore(run.failed - 1) : "";
    return [run.node && msg.notices.failed(run.node, more), reason(run.error)].filter(Boolean).join(": ") || msg.notices.failed2;
  }
  // Several of the same measure are told apart by their nodes.
  const same = new Set(run.scores.map((s) => s.name)).size < run.scores.length;
  const scores = run.scores.map((s) => `${same ? s.node : nameOf(s.name)} ${formatValue(s.value)}`);
  return scores.join(", ") || msg.notices.done;
}

const SHORT: Record<string, string> = { mse: "MSE", mae: "MAE", rmse: "RMSE", r2: "R²" };
function nameOf(metric: string): string {
  const text = SHORT[metric] ?? metric.replace("val_", "validation ").replaceAll("_", " ");
  return text.charAt(0).toUpperCase() + text.slice(1);
}

/** Those that ended since `before` and are worth interrupting for: a short one that went well is not. */
export const justEnded = (before: Notice[], now: Notice[]) =>
  now.filter(
    (run) =>
      !isActive(run.status) && run.status !== "cancelled" && (wentWrong(run) || (run.seconds ?? 0) >= 10) &&
      before.some((b) => b.id === run.id && isActive(b.status)),
  );
