import { msg } from "./i18n";
import type { Sync } from "./api";

export interface Light {
  /** Full and green, an empty ring, red with a mark, or the word itself. */
  kind: "off" | "good" | "away" | "bad";
  text: string;
}

/** "120 of 500 synced" */
export const progress = ({ projects, coming }: Sync) =>
  msg.syncLight.ofSynced(projects.filter((p) => p.status === "synced").length, projects.length + coming);

/** One light for the account: the project that needs the user most decides. */
export function lightOf(online: boolean | null | undefined, sync: Sync | undefined, offline = false): Light {
  if (offline) return { kind: "off", text: msg.syncLight.workingOffline };
  const projects = sync?.projects ?? [];
  const stuck = projects.filter((p) => p.status !== "synced" && p.status !== "waiting").length;
  if (stuck) return { kind: "bad", text: stuck === 1 ? msg.syncLight.n1ProjectNeedsYou : msg.syncLight.projectsNeedYou(stuck) };
  if (online === false || sync?.error) return { kind: "away", text: msg.syncLight.offline };
  const waiting = projects.filter((p) => p.status === "waiting").length + (sync?.coming ?? 0);
  if (sync && waiting) return { kind: "away", text: waiting === 1 ? msg.syncLight.syncing : `${progress(sync)}…` };
  return { kind: "good", text: projects.length ? msg.syncLight.synced : msg.syncLight.connected };
}
