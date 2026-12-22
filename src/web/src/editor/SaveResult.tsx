import { useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { api, ApiError, type Level, type Place } from "../api";
import { portLabel } from "../graph";
import { FormDialog, useToast } from "../ui";
import { LevelField, NameField } from "./Saved";

/** Keeps a node's result. A name that is taken is not used twice: it is replaced, or changed. */
export function SaveResult(props: {
  nodeId: string;
  title: string;
  ports: { ref: string; name: string }[];
  here: Omit<Place, "level">;
  onClose: () => void;
}) {
  const { ports } = props;
  const [name, setName] = useState(props.title);
  // The name and level that were refused, but can be replaced.
  const [taken, setTaken] = useState("");
  const [level, setLevel] = useState<Level>("workflow");
  const queryClient = useQueryClient();
  const toast = useToast();
  const wanted = `${level}/${name.trim()}`;
  const replace = taken === wanted;
  return (
    <FormDialog
      title="Save result"
      submit={replace ? "Replace" : "Save"}
      onClose={props.onClose}
      onSubmit={async ({ description = "", port = "" }) => {
        try {
          const node = `${props.nodeId}:${port || ports[0]!.ref}`;
          await api.saveResult({ ...props.here, level }, node, name.trim(), description, replace);
        } catch (e) {
          if (e instanceof ApiError && e.status === 409) {
            const { by_saver, suggestion } = e.detail as { by_saver: boolean; suggestion: string };
            if (by_saver) setName(suggestion);
            else setTaken(wanted);
          }
          throw e;
        }
        await queryClient.invalidateQueries({ queryKey: ["saved"] });
        toast(`${replace ? "Replaced" : "Saved"} ${name.trim()}. Find it under Saved.`);
      }}
    >
      <p>Keeps this node's current result as it is now, so you can use it again without running the node.</p>
      <NameField value={name} onChange={setName} />
      {ports.length > 1 && (
        <label className="field">
          Output
          <select name="port">
            {ports.map((p) => (
              <option key={p.ref} value={p.ref}>
                {portLabel(p.name)}
              </option>
            ))}
          </select>
        </label>
      )}
      <LevelField value={level} onChange={setLevel} />
      <label className="field">
        Description <small>Optional</small>
        <textarea name="description" dir="auto" rows={2} />
      </label>
    </FormDialog>
  );
}
