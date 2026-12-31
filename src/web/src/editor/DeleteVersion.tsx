import { msg } from "../i18n";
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
      title={places.length ? msg.deleteVersion.versionIsInUse(version.number) : msg.deleteVersion.deleteVersion(version.number)}
      submit={msg.deleteVersion.deleteVersion2}
      danger
      blocked={uses.isFetching || !uses.data || places.length > 0}
      onClose={onClose}
      onSubmit={async () => {
        await api.deleteVersion(id, version.number);
        void queryClient.invalidateQueries({ queryKey: ["subflows"] });
        await queryClient.invalidateQueries({ queryKey: ["subflow", id] });
        toast(msg.deleteVersion.deletedVersion(version.number));
      }}
    >
      {uses.error && (
        <p className="error" role="alert">
          {errorText(uses.error)}
        </p>
      )}
      {places.length > 0 ? (
        <>
          <p>{msg.deleteVersion.toDeleteItFirst}</p>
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
            ? msg.deleteVersion.itIsTheOnly
            : msg.deleteVersion.theCanvasAndThe}{" "}{msg.deleteVersion.ifAWorkflowsHistory}
        </p>
      )}
    </FormDialog>
  );
}
