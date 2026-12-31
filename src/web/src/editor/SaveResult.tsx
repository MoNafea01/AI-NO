import { msg } from "../i18n";
import { Icon } from "../icons";
import { useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { ApiError, type Level, type Place, type RunPlace } from "../api";
import { useApi } from "../where";
import { type Port, portLabel } from "../graph";
import { errorText, FormDialog, saveBlob, useToast } from "../ui";
import { LevelField, NameField } from "./Saved";

/** `all` adds a first choice, with an empty value, for all of them together. */
function OutputField({ ports, all }: { ports: Port[]; all?: string }) {
  return (
    <label className="field">
      {msg.saveResult.output}
      <select name="port">
        {all && <option value="">{all}</option>}
        {ports.map((p) => (
          <option key={p.key} value={p.key}>
            {portLabel(p.name)}
          </option>
        ))}
      </select>
    </label>
  );
}

/** Downloads a node's result to the computer of whoever looks at the page, also from a server. */
export function DownloadResult({ nodeId, title, ports, place }: { nodeId: string; title: string; ports: Port[]; place: RunPlace }) {
  const api = useApi();
  const [choosing, setChoosing] = useState(false);
  const [busy, setBusy] = useState(false);
  const toast = useToast();
  /** One output, or all that the node shows. */
  async function download(key: string) {
    const port = ports.find((p) => p.key === key);
    const { blob, format } = await api.downloadResult(nodeId, port ? [port.key] : ports.map((p) => p.key), place);
    saveBlob(blob, `${title}${port ? ` ${portLabel(port.name)}` : ""}.${format}`);
  }
  async function now() {
    setBusy(true);
    try {
      await download("");
    } catch (e) {
      toast(errorText(e), { tone: "bad" });
    }
    setBusy(false);
  }
  return (
    <>
      <button className="button quiet" disabled={busy} onClick={() => (ports.length > 1 ? setChoosing(true) : void now())}>
        <Icon name="download" />
        {busy ? msg.saveResult.preparing : msg.saveResult.download}
      </button>
      {choosing && (
        <FormDialog
          title={msg.saveResult.downloadResult}
          submit={msg.saveResult.download}
          onClose={() => setChoosing(false)}
          onSubmit={({ port = "" }) => download(port)}
        >
          <OutputField ports={ports} all={msg.saveResult.allOutputsZip} />
          <p className="hint">{msg.saveResult.tablesAreCsvFiles}</p>
        </FormDialog>
      )}
    </>
  );
}

/** Keeps a node's result. A name that is taken is not used twice: it is replaced, or changed. */
export function SaveResult(props: {
  nodeId: string;
  title: string;
  ports: Port[];
  here: Omit<Place, "level">;
  onClose: () => void;
}) {
  const api = useApi();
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
      title={msg.saveResult.saveResult}
      submit={replace ? msg.saveResult.replace : msg.saveResult.save}
      onClose={props.onClose}
      onSubmit={async ({ description = "", port = "" }) => {
        try {
          const chosen = port ? [port] : ports.map((p) => p.key);
          await api.saveResult({ ...props.here, level }, props.nodeId, chosen, name.trim(), description, replace);
        } catch (e) {
          if (e instanceof ApiError && e.status === 409) {
            const { by_saver, suggestion } = e.detail as { by_saver: boolean; suggestion: string };
            if (by_saver) setName(suggestion);
            else setTaken(wanted);
          }
          throw e;
        }
        await queryClient.invalidateQueries({ queryKey: ["saved"] });
        toast(msg.saveResult.findItUnderSaved(replace ? msg.saveResult.replaced : msg.saveResult.saved, name.trim()));
      }}
    >
      <p>{msg.saveResult.keepsWhatThisNode}</p>
      <NameField value={name} onChange={setName} />
      {ports.length > 1 && <OutputField ports={ports} all={msg.saveResult.allOutputs} />}
      <LevelField value={level} onChange={setLevel} />
      <label className="field">
        {msg.saveResult.description} <small>{msg.saveResult.optional}</small>
        <textarea name="description" dir="auto" rows={2} />
      </label>
    </FormDialog>
  );
}
