import { type FormEvent, type ReactNode, useState } from "react";
import { api } from "./api";
import { errorText, Mark } from "./ui";

/** Email and password, to sign in or for a new account. */
export function Credentials(props: {
  isNew: boolean;
  onChange: (isNew: boolean) => void;
  /** May throw: the message is shown. */
  onSubmit: (email: string, password: string) => Promise<unknown>;
  onCancel?: () => void;
  children: ReactNode;
}) {
  const { isNew } = props;
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    setBusy(true);
    setError("");
    try {
      await props.onSubmit(String(form.get("email")), String(form.get("password")));
    } catch (e) {
      setError(errorText(e));
      setBusy(false);
    }
  }

  return (
    <form onSubmit={submit}>
      {props.children}
      <label className="field">
        Email
        <input name="email" type="email" autoComplete="username" required autoFocus />
      </label>
      <label className="field">
        Password
        <input
          name="password"
          type="password"
          autoComplete={isNew ? "new-password" : "current-password"}
          minLength={isNew ? 8 : undefined}
          required
        />
        {isNew && <small>At least 8 characters</small>}
      </label>
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
      <button className="button primary" disabled={busy}>
        {isNew ? "Create account" : "Sign in"}
      </button>
      {props.onCancel && (
        <button type="button" className="button quiet" onClick={props.onCancel}>
          Cancel
        </button>
      )}
      <button
        type="button"
        className="link"
        onClick={() => {
          props.onChange(!isNew);
          setError("");
        }}
      >
        {isNew ? "I already have an account" : "Create an account"}
      </button>
    </form>
  );
}

export function Login({ onSignedIn }: { onSignedIn: () => void }) {
  const [isNew, setIsNew] = useState(false);
  return (
    <main className="login">
      <Credentials
        isNew={isNew}
        onChange={setIsNew}
        onSubmit={async (email, password) => {
          if (isNew) await api.register(email, password);
          await api.login(email, password);
          onSignedIn();
        }}
      >
        <h1>
          <Mark /> AI-NO
        </h1>
        <p>{isNew ? "Create an account to build and run workflows." : "Sign in to your workflows."}</p>
      </Credentials>
    </main>
  );
}
