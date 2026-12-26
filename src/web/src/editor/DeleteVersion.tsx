import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "react-router";
import { type SubflowVersion } from "../api";
import { useApi } from "../where";
import { errorText, FormDialog, useToast } from "../ui";

/** Deletes a published version, unless a workflow uses it. */
export function DeleteVersion(props: {
  id: string;
  version: SubflowVersion;
  /** There is no other version. */
  only: boolean;
  onClose: () => void;
}) {
  const api = useApi();
  const { id, version, onClose } = props;
  const queryClient = useQueryClient();
  const toast = useToast();
  const uses = useQuery({ queryKey: ["subflow-uses", id], queryFn: () => api.subflowUses(id), staleTime: 0 });
  const here = uses.data?.filter((u) => u.version === version.number) ?? [];
  const places = [...new Map(here.map((u) => [u.workflow_id, u])).values()];
  return (
    <FormDialog
      title={places.length ? `Version ${version.number} is in use` : `Delete version ${version.number}?`}
      submit="Delete version"
      danger
      blocked={uses.isFetching || !uses.data || places.length > 0}
      onClose={onClose}
      onSubmit={async () => {
        await api.deleteVersion(id, version.number);
        void queryClient.invalidateQueries({ queryKey: ["subflows"] });
        await queryClient.invalidateQueries({ queryKey: ["subflow", id] });
        toast(`Deleted version ${version.number}`);
      }}
    >
      {uses.error && (
        <p className="error" role="alert">
          {errorText(uses.error)}
        </p>
      )}
      {places.length > 0 ? (
        <>
          <p>To delete it, first use another version in these workflows, or take the subflow out of them:</p>
          <ul className="publish-list">
            {places.map((u) => (
              <li key={u.workflow_id}>
                <Link to={`/projects/${u.project_id}/${u.workflow_id}`} dir="auto">
                  {u.project} / {u.workflow}
                </Link>
              </li>
            ))}
          </ul>
        </>
      ) : (
        <p>
          {props.only
            ? "It is the only version, so the subflow can't be used until you publish it again. The canvas stays as it is."
            : "The canvas and the other versions stay as they are."}{" "}
          If a workflow's history has this version, restoring it
          brings ordinary nodes in its place. This can't be undone.
        </p>
      )}
    </FormDialog>
  );
}
