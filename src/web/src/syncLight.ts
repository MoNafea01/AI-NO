import type { Sync } from "./api";

export interface Light {
  /** Full and green, an empty ring, or red with a mark. */
  kind: "good" | "away" | "bad";
  text: string;
}

/** "120 of 500 synced" */
export const progress = ({ projects, coming }: Sync) =>
  `${projects.filter((p) => p.status === "synced").length} of ${projects.length + coming} synced`;

/** One light for the account: the project that needs the user most decides. */
export function lightOf(online: boolean | null | undefined, sync: Sync | undefined): Light {
  const projects = sync?.projects ?? [];
  const stuck = projects.filter((p) => p.status !== "synced" && p.status !== "waiting").length;
  if (stuck) return { kind: "bad", text: stuck === 1 ? "1 project needs you" : `${stuck} projects need you` };
  if (online === false || sync?.error) return { kind: "away", text: "Offline" };
  const waiting = projects.filter((p) => p.status === "waiting").length + (sync?.coming ?? 0);
  if (sync && waiting) return { kind: "away", text: waiting === 1 ? "Syncing…" : `${progress(sync)}…` };
  return { kind: "good", text: projects.length ? "Synced" : "Connected" };
}
