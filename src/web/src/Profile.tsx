import { useQuery, useQueryClient } from "@tanstack/react-query";
import { type FormEvent, type ReactNode, useState } from "react";
import { api } from "./api";
import { useAccount } from "./App";
import { NameFields, nameIn, NewPassword, RecoveryFields, recoveryIn } from "./Login";
import { errorText } from "./ui";

/** The account that is signed in, as the menu in the header knows it. */
export function useMe() {
  const { isLocal } = useAccount();
  return useQuery({ queryKey: ["account"], queryFn: isLocal ? api.account : api.me }).data;
}

/** Stops or starts everything that AI-NO does on the internet by itself. */
export function useWorkOffline() {
  const queryClient = useQueryClient();
  return async (on: boolean) => {
    queryClient.setQueryData(["account"], await api.workOffline(on));
    for (const key of ["sync", "installation"]) void queryClient.invalidateQueries({ queryKey: [key] });
  };
}

/** For settings that are kept on the server. */
export function OnlineOnly({ children }: { children: ReactNode }) {
  const me = useMe();
  const workOffline = useWorkOffline();
  const [error, setError] = useState("");
  if (!me?.offline) return children;
  return (
    <>
      <p>You are working offline. This is kept on the server, so go online to see or change it.</p>
      <div>
        <button className="button" onClick={() => void workOffline(false).catch((e) => setError(errorText(e)))}>
          Go online
        </button>
      </div>
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
    </>
  );
}

/** One part of the settings that is saved with a button. */
function Part(props: {
  title: string;
  submit: string;
  done: string;
  onSubmit: (text: (field: string) => string) => Promise<unknown>;
  children: ReactNode;
}) {
  const [error, setError] = useState("");
  const [state, setState] = useState<"" | "busy" | "done">("");
  /** Goes up when it was saved, to empty what was typed. */
  const [round, setRound] = useState(0);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    setError("");
    setState("busy");
    try {
      await props.onSubmit((field) => String(form.get(field) ?? ""));
      setState("done");
      setRound(round + 1);
    } catch (e) {
      setError(errorText(e));
      setState("");
    }
  }

  function edited() {
    setError("");
    if (state === "done") setState("");
  }

  return (
    <form className="settings-part" onSubmit={submit} onChange={edited}>
      <fieldset key={round}>
        <legend>{props.title}</legend>
        {props.children}
      </fieldset>
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
      <div className="settings-save">
        <button className="button primary" disabled={state === "busy"}>
          {props.submit}
        </button>
        <span role="status">{state === "done" && props.done}</span>
      </div>
    </form>
  );
}

export function ProfileSetting() {
  const { isLocal } = useAccount();
  const queryClient = useQueryClient();
  const me = useMe();
  if (!me?.email) return null;
  return (
    <>
      <Part
        title="Your name"
        submit="Save name"
        done="Saved"
        onSubmit={async (text) => {
          const name = nameIn(text);
          queryClient.setQueryData(["account"], await (isLocal ? api.accountName(name) : api.setMe(name)));
        }}
      >
        <NameFields now={me} />
      </Part>
      <fieldset>
        <legend>Email</legend>
        <p className="settings-value" dir="ltr">{me.email}</p>
        <p className="hint">You sign in with it, so it can't be changed.</p>
      </fieldset>
    </>
  );
}

export function SecuritySetting() {
  const { isLocal } = useAccount();
  const queryClient = useQueryClient();
  const email = useMe()?.email;
  const question = useQuery({
    queryKey: ["recovery-question", email],
    queryFn: () => (isLocal ? api.accountQuestion(email!) : api.recoveryQuestion(email!)),
    enabled: !!email,
    retry: false,
    staleTime: Infinity,
  });
  if (!email) return null;
  return (
    <>
      <Part
        title="Password"
        submit="Change password"
        done="Changed. Your other devices have to sign in again."
        onSubmit={(text) => {
          const values = { current_password: text("current-password"), password: text("password") };
          return isLocal ? api.accountPassword(values) : api.changePassword(values);
        }}
      >
        <CurrentPassword />
        <NewPassword label="New password" />
      </Part>
      <Part
        title="If you forget your password"
        submit="Change question"
        done="Changed"
        onSubmit={async (text) => {
          const values = { current_password: text("current-password"), ...recoveryIn(text) };
          await (isLocal ? api.accountRecovery(values) : api.changeRecovery(values));
          queryClient.setQueryData(["recovery-question", email], { question: values.recovery_question });
        }}
      >
        {question.data && (
          <p className="hint">
            AI-NO asks you now: <bdi>{question.data.question}</bdi>
          </p>
        )}
        <RecoveryFields label="Ask me instead" />
        <CurrentPassword />
      </Part>
    </>
  );
}

function CurrentPassword() {
  return (
    <label className="field">
      Current password
      <input name="current-password" type="password" autoComplete="current-password" required />
    </label>
  );
}
