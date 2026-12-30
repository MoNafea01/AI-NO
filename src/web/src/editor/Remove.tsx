import { msg } from "../i18n";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import type { ReactNode } from "react";
import type { Saved } from "../api";
import { useApi } from "../where";
import { isFullPath, nodeTitle } from "../graph";
import { DeleteSubflow } from "../Subflows";
import { FormDialog } from "../ui";
import type { NewNode } from "./dnd";
import { trainedQuery } from "./InferenceNodes";
import { placeNames, savedQuery } from "./Saved";

/** Asks before something in the palette is deleted, and says what uses it. */
export function RemoveDialog({ item, pid, wid, onClose }: { item: NewNode; pid: string; wid: string; onClose: () => void }) {
  if (item.kind === "file") return <DeleteFile pid={pid} name={item.name} onClose={onClose} />;
  if (item.kind === "saved") return <DeleteSaved pid={pid} wid={wid} id={item.id} onClose={onClose} />;
  if (item.kind === "trained") return <DeleteTrained flow={pid} id={item.id} onClose={onClose} />;
  if (item.kind === "subflow") return <RemoveSubflow id={item.id} name={item.name} onClose={onClose} />;
  return null;
}

function RemoveSubflow({ id, name, onClose }: { id: string; name: string; onClose: () => void }) {
  const queryClient = useQueryClient();
  return (
    <DeleteSubflow
      subflow={{ id, name }}
      onClose={onClose}
      onDeleted={() => void queryClient.invalidateQueries({ queryKey: ["subflows"] })}
    />
  );
}

function DeleteFile({ pid, name, onClose }: { pid: string; name: string; onClose: () => void }) {
  const api = useApi();
  const queryClient = useQueryClient();
  const nodes = useQuery({ queryKey: ["project-nodes", pid], queryFn: () => api.projectNodes(pid), staleTime: 0 });
  const users = nodes.data?.filter((n) => n.params?.dataset_path === name) ?? [];
  return (
    <FormDialog
      title={msg.remove.deleteText(name)}
      submit={msg.remove.deleteFile}
      danger
      onClose={onClose}
      onSubmit={async () => {
        await api.deleteFile(pid, name);
        await queryClient.invalidateQueries({ queryKey: ["files", pid] });
      }}
    >
      {users.length > 0 && (
        <p>
          {msg.remove.itIsUsedBy} <span dir="auto">{[...new Set(users.map(nodeTitle))].join(", ")}</span> {msg.remove.inThisProjectWhich}
        </p>
      )}
      <p>{msg.remove.thisCantBeUndone}</p>
    </FormDialog>
  );
}

function DeleteSaved({ pid, wid, id, onClose }: { pid: string; wid: string; id: string; onClose: () => void }) {
  const api = useApi();
  const item = useQuery(savedQuery(api, pid, wid)).data?.find((s) => s.id === id);
  return item ? <DeleteResult item={item} onClose={onClose} /> : null;
}

function DeleteTrained({ flow, id, onClose }: { flow: string; id: string; onClose: () => void }) {
  const api = useApi();
  const item = useQuery(trainedQuery(api, flow)).data?.find((t) => t.id === id);
  if (!item) return null;
  return (
    <DeleteResult item={{ ...item, id }} onClose={onClose}>
      {item.versions.length > 0 && <p>{msg.remove.publishedVersionsHaveTheir}</p>}
    </DeleteResult>
  );
}

function DeleteResult(props: {
  item: Pick<Saved, "id" | "name" | "path" | "used_in">;
  onClose: () => void;
  children?: ReactNode;
}) {
  const api = useApi();
  const { item } = props;
  const queryClient = useQueryClient();
  const outside = isFullPath(item.path ?? "");
  return (
    <FormDialog
      title={outside ? msg.remove.removeFromTheList(item.name) : msg.remove.deleteText(item.name)}
      submit={outside ? msg.remove.removeFromList : msg.remove.deleteSavedResult}
      danger
      onClose={props.onClose}
      onSubmit={async () => {
        await api.deleteSaved(item.id);
        void queryClient.invalidateQueries({ queryKey: ["nodes"] });
        await Promise.all(["saved", "trained"].map((key) => queryClient.invalidateQueries({ queryKey: [key] })));
      }}
    >
      {outside && <p>{msg.remove.theFileStaysAt(item.path)}</p>}
      {item.used_in.length > 0 && (
        <p>
          {msg.remove.itIsUsedIn} <span dir="auto">{placeNames(item.used_in)}</span>{msg.remove.whatUsesItThere}
        </p>
      )}
      {props.children}
      {!outside && <p>{msg.remove.thisCantBeUndone}</p>}
    </FormDialog>
  );
}
