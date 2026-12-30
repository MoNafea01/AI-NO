import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useId, useRef, useState } from "react";
import { api, type Installation } from "./api";
import { useAccount } from "./App";
import { sayClosed, useInstallation, useInstallationStatus } from "./Installation";
import { useMe } from "./Profile";
import { errorText } from "./ui";

const megabytes = (bytes: number) => `${Math.round(bytes / 1e6)} MB`;

/** Runs a request that answers with the new state of the installation, and keeps what went wrong. */
function useChange() {
  const queryClient = useQueryClient();
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  async function change(run: () => Promise<Installation>) {
    setError("");
    setBusy(true);
    try {
      queryClient.setQueryData(["installation"], await run());
      return true;
    } catch (e) {
      setError(errorText(e));
      return false;
    } finally {
      setBusy(false);
    }
  }
  return { change, error, busy };
}

/**
 * Downloads the new version and installs it. The dialog stays in front meanwhile, so that AI-NO does not close
 * while something is being edited.
 */
function UpdateDialog({ onClose }: { onClose: () => void }) {
  const queryClient = useQueryClient();
  const ref = useRef<HTMLDialogElement>(null);
  const titleId = useId();
  const installation = useInstallation();
  const { change, error } = useChange();
  const [wanted, setWanted] = useState(false);
  const [installing, setInstalling] = useState(false);
  useEffect(() => ref.current?.showModal(), []);

  const update = installation?.update;
  const running = !!installation?.running;
  const downloading = update?.percent != null;

  async function install() {
    setInstalling(true);
    if (await change(api.installUpdate)) sayClosed(queryClient, "updating");
    else setInstalling(false);
  }
  // A run that is still going is not stopped without asking.
  const go = wanted && !!update?.ready && !running && !installing && !error;
  useEffect(() => {
    if (go) void install();
  });

  if (!update?.latest) return null;
  const problem = error || (!downloading && update.error);

  async function start() {
    setWanted(true);
    if (update!.ready) await install();
    else await change(api.downloadUpdate);
  }
  function close() {
    if (downloading) void change(api.cancelUpdate);
    onClose();
  }

  return (
    <dialog ref={ref} className="dialog" aria-labelledby={titleId} onClose={close}>
      <h2 id={titleId}>AI-NO {update.latest}</h2>
      {update.notes && (
        <div className="release-notes" dir="auto">
          {update.notes}
        </div>
      )}
      {downloading || installing ? (
        <div className="torch-progress">
          <span role="status">{installing ? "Installing…" : `Downloading: ${update.percent}%`}</span>
          <progress max={100} value={installing ? undefined : update.percent!} aria-label="Update" />
        </div>
      ) : (
        <p className="hint">
          AI-NO closes, installs the update and opens again. Your projects stay as they are.
          {!update.ready && update.size ? ` The download is ${megabytes(update.size)}.` : ""}
        </p>
      )}
      {running && !installing && <p role="status">A workflow is running. Updating stops it.</p>}
      {problem && (
        <p className="error" role="alert">
          {problem}
        </p>
      )}
      {!installing && (
        <div className="dialog-actions">
          <button className="button quiet" onClick={() => ref.current?.close()}>
            {downloading ? "Cancel" : "Later"}
          </button>
          {!downloading && (
            <button className="button primary" onClick={() => void start()}>
              {update.ready && running ? "Stop it and update" : "Update"}
            </button>
          )}
        </div>
      )}
    </dialog>
  );
}

/** Says once per opening that there is a newer version. */
export function UpdateNotice() {
  const update = useInstallation()?.update;
  const [open, setOpen] = useState(false);
  const [later, setLater] = useState(false);
  const offline = useMe()?.offline;
  if (open) {
    return (
      <UpdateDialog
        onClose={() => {
          setOpen(false);
          setLater(true);
        }}
      />
    );
  }
  if (!update?.latest || later || offline) return null;
  return (
    <div className="update-notice" role="status">
      <span>AI-NO {update.latest} is available.</span>
      <button className="button primary" onClick={() => setOpen(true)}>
        Update…
      </button>
      <button className="button quiet" onClick={() => setLater(true)}>
        Later
      </button>
    </div>
  );
}

/** The version of what is open, and of the server it works with. A release gives both the same. */
export function AboutSetting() {
  const { isLocal } = useAccount();
  const health = useQuery({ queryKey: ["health"], queryFn: api.health, staleTime: Infinity }).data;
  const me = useMe();
  if (!health) return null;
  const server = isLocal && me?.email ? me.server_version : null;
  return (
    <>
      <fieldset>
        <legend>Version</legend>
        <dl className="versions">
          <dt>{isLocal ? "AI-NO on this computer" : "AI-NO"}</dt>
          <dd>
            {health.version}
            {health.build && <small>build {health.build}</small>}
          </dd>
          {isLocal && me?.email && (
            <>
              <dt>
                Server <small dir="ltr">{me.server?.replace(/^https?:\/\//, "")}</small>
              </dt>
              <dd>{server ?? "Not known while offline"}</dd>
            </>
          )}
        </dl>
        {server && server !== health.version && (
          <p className="hint">They work best with the same version. Update the older one if something can't be synced.</p>
        )}
      </fieldset>
      <UpdateSetting />
    </>
  );
}

function UpdateSetting() {
  const installation = useInstallation();
  const status = useInstallationStatus();
  const update = installation?.can_quit ? installation.update : null; // only an installed copy is updated
  const offline = !!useMe()?.offline;
  const { change, error, busy } = useChange();
  const [checked, setChecked] = useState(false);
  const [open, setOpen] = useState(false);
  if (!update && status.isError) return <fieldset><legend>Updates</legend><p className="error" role="alert">Could not check installation: {errorText(status.error)}</p><button className="button" onClick={() => void status.refetch()}>Try again</button></fieldset>;
  if (!update) return null;
  return (
    <fieldset>
      <legend>Updates</legend>
      <div className="torch-row">
        {update.latest && (
          <button className="button primary" onClick={() => setOpen(true)}>
            Update to {update.latest}…
          </button>
        )}
        <button
          className="button"
          disabled={busy}
          onClick={() => void change(api.checkForUpdate).then(setChecked)}
        >
          {busy ? "Checking…" : "Check for updates"}
        </button>
      </div>
      <p className="hint" role="status">
        {checked && !error && !update.latest
          ? "You have the latest version."
          : offline
          ? "You can update while working offline. This only downloads the update: nothing is synced, and your projects and workflows stay as they are."
          : "AI-NO asks GitHub for a new version each time it opens, and sends nothing about you or your projects."}
      </p>
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
      {open && <UpdateDialog onClose={() => setOpen(false)} />}
    </fieldset>
  );
}
