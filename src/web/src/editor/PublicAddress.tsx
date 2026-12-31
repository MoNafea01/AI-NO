import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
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
          Public address{" "}
          {address && (
            <span className="run-word running" role="status">
              Public
            </span>
          )}
        </h2>
        {address ? (
          <button className="button" disabled={busy} onClick={() => void run(() => api.makePrivate(id))}>
            Turn off
          </button>
        ) : (
          <button className="button" disabled={busy || !endpoint.running} onClick={() => setAsking(true)}>
            Turn on
          </button>
        )}
      </div>
      {address ? (
        <>
          <Copied label="Address for other computers" value={address} />
          <p className="hint">
            Whoever has this address and the key can ask the model. It turns off at{" "}
            {new Date(until!).toLocaleTimeString("en", { hour: "numeric", minute: "2-digit" })}, or when AI-NO closes.
          </p>
        </>
      ) : (
        <p className="hint">
          {endpoint.running
            ? "Lets programs on other computers ask this flow, for a test or a demo. It uses ngrok, with a free account of your own."
            : "Start the endpoint first, then programs on other computers can ask it too."}
        </p>
      )}
      {!access.address && access.has_token && (
        <button className="button quiet" disabled={busy} onClick={() => void run(api.forgetPublicToken)}>
          Forget the ngrok token
        </button>
      )}
      {asking && (
        <FormDialog
          title="Turn on the public address?"
          submit="Turn on"
          onClose={() => setAsking(false)}
          onSubmit={async ({ token = "" }) => queryClient.setQueryData(["public"], await api.makePublic(id, token.trim()))}
        >
          <ul className="public-notes">
            <li>Anyone with the address and the key can use the model and see its answers. Making a new key stops the old one at once.</li>
            <li>Requests and answers pass through ngrok.</li>
            <li>It works while AI-NO is open and this computer is awake, for 8 hours at most.</li>
            <li>Only predictions of this flow are public, not your projects or AI-NO itself.</li>
          </ul>
          <label className="field">
            {access.has_token ? "Another ngrok token (optional)" : "ngrok token"}
            <input name="token" type="password" autoComplete="off" spellCheck={false} maxLength={200} required={!access.has_token} autoFocus={!access.has_token} />
            <small>
              {access.has_token ? (
                "Leave it empty to use the one you gave before."
              ) : (
                <>
                  Copy it from{" "}
                  <a href="https://dashboard.ngrok.com/get-started/your-authtoken" target="_blank" rel="noreferrer">
                    your ngrok dashboard
                  </a>
                  . AI-NO keeps it on this computer only.
                </>
              )}
            </small>
          </label>
        </FormDialog>
      )}
    </section>
  );
}
