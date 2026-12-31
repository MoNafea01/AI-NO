import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { msg } from "../i18n";
import { Icon } from "../icons";
import { api, type Endpoint, type PublicAccess } from "../api";
import { useFlowPlace } from "../where";
import { errorText, FormDialog, useToast } from "../ui";
import { Copied } from "./Copied";

/** Which flows of this computer programs elsewhere can ask. */
export function usePublic() {
  const { isHere } = useFlowPlace();
  return useQuery({
    queryKey: ["public"],
    queryFn: api.publicAccess,
    enabled: isHere,
    staleTime: 0,
    // It ends by itself after some hours.
    refetchInterval: (query) => (query.state.data?.address ? 15_000 : false),
  }).data;
}

/** The whole address for programs elsewhere, while there is one. */
export const publicAddress = (access: PublicAccess | undefined, id: string, path: string) =>
  access?.address && id in access.flows ? access.address + path : null;

export function PublicAddress({ id, endpoint }: { id: string; endpoint: Endpoint }) {
  const access = usePublic();
  const queryClient = useQueryClient();
  const toast = useToast();
  const [asking, setAsking] = useState(false);
  const [busy, setBusy] = useState(false);
  if (!access) return null;
  const address = publicAddress(access, id, endpoint.path);
  const until = access.flows[id];

  async function run(change: () => Promise<PublicAccess>) {
    setBusy(true);
    try {
      queryClient.setQueryData(["public"], await change());
    } catch (e) {
      toast(errorText(e), { tone: "bad" });
    }
    setBusy(false);
  }

  return (
    <section>
      <div className="section-title">
        <h2>
          {msg.publicAddress.title}{" "}
          {address && (
            <span className="run-word running" role="status">
              {msg.publicAddress.public}
            </span>
          )}
        </h2>
        {address ? (
          <button className="button" disabled={busy} onClick={() => void run(() => api.makePrivate(id))}>
            {msg.publicAddress.turnOff}
          </button>
        ) : (
          <button className="button" disabled={busy || !endpoint.running} onClick={() => setAsking(true)}>
            {msg.publicAddress.turnOn}
          </button>
        )}
      </div>
      {address ? (
        <>
          <Copied label={msg.publicAddress.forOthers} value={address} />
          <p className="hint">
            {msg.publicAddress.turnsOffAt(new Date(until!).toLocaleTimeString("en", { hour: "numeric", minute: "2-digit" }))}
          </p>
        </>
      ) : (
        <p className="hint">
          {endpoint.running
            ? msg.publicAddress.letsPrograms
            : msg.publicAddress.startFirst}
        </p>
      )}
      {!access.address && access.has_token && (
        <button className="button quiet" disabled={busy} onClick={() => void run(api.forgetPublicToken)}>
          <Icon name="trash" />
          {msg.publicAddress.forgetToken}
        </button>
      )}
      {asking && (
        <FormDialog
          title={msg.publicAddress.ask}
          submit={msg.publicAddress.turnOn}
          onClose={() => setAsking(false)}
          onSubmit={async ({ token = "" }) => queryClient.setQueryData(["public"], await api.makePublic(id, token.trim()))}
        >
          <ul className="public-notes">
            <li>{msg.publicAddress.noteKey}</li>
            <li>{msg.publicAddress.noteNgrok}</li>
            <li>{msg.publicAddress.noteHours}</li>
            <li>{msg.publicAddress.noteOnly}</li>
          </ul>
          <label className="field">
            {access.has_token ? msg.publicAddress.anotherToken : msg.publicAddress.token}
            <input name="token" type="password" autoComplete="off" spellCheck={false} maxLength={200} required={!access.has_token} autoFocus={!access.has_token} />
            <small>
              {access.has_token ? (
                msg.publicAddress.leaveEmpty
              ) : (
                <>
                  {msg.publicAddress.copyFrom}{" "}
                  <a href="https://dashboard.ngrok.com/get-started/your-authtoken" target="_blank" rel="noreferrer">
                    {msg.publicAddress.dashboard}
                  </a>
                  {msg.publicAddress.keptHere}
                </>
              )}
            </small>
          </label>
        </FormDialog>
      )}
    </section>
  );
}
