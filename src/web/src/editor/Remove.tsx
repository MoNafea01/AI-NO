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
      title={`Delete ${name}?`}
      submit="Delete file"
      danger
      onClose={onClose}
      onSubmit={async () => {
        await api.deleteFile(pid, name);
        await queryClient.invalidateQueries({ queryKey: ["files", pid] });
      }}
    >
      {users.length > 0 && (
        <p>
          It is used by <span dir="auto">{[...new Set(users.map(nodeTitle))].join(", ")}</span> in this project, which will
          fail the next time it runs.
        </p>
      )}
      <p>This can't be undone.</p>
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
      {item.versions.length > 0 && <p>Published versions have their own copy of it, and go on answering.</p>}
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
      title={outside ? `Remove ${item.name} from the list?` : `Delete ${item.name}?`}
      submit={outside ? "Remove from list" : "Delete saved result"}
      danger
      onClose={props.onClose}
      onSubmit={async () => {
        await api.deleteSaved(item.id);
        void queryClient.invalidateQueries({ queryKey: ["nodes"] });
        await Promise.all(["saved", "trained"].map((key) => queryClient.invalidateQueries({ queryKey: [key] })));
      }}
    >
      {outside && <p>The file stays at {item.path}.</p>}
      {item.used_in.length > 0 && (
        <p>
          It is used in <span dir="auto">{placeNames(item.used_in)}</span>. What uses it there will fail the next time it
          runs.
        </p>
      )}
      {props.children}
      {!outside && <p>This can't be undone.</p>}
    </FormDialog>
  );
}
