import { type FormEvent, useState } from "react";
import { api } from "./api";
import { errorText, Mark } from "./ui";

export function Login({ onSignedIn }: { onSignedIn: () => void }) {
  const [isNew, setIsNew] = useState(false);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const email = String(form.get("email"));
    const password = String(form.get("password"));
    setBusy(true);
    setError("");
    try {
      if (isNew) await api.register(email, password);
      await api.login(email, password);
      onSignedIn();
    } catch (e) {
      setError(errorText(e));
      setBusy(false);
    }
  }

  return (
    <main className="login">
      <form onSubmit={submit}>
        <h1>
          <Mark /> AI-NO
        </h1>
        <p>{isNew ? "Create an account to build and run workflows." : "Sign in to your workflows."}</p>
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
        <button
          type="button"
          className="link"
          onClick={() => {
            setIsNew(!isNew);
            setError("");
          }}
        >
          {isNew ? "I already have an account" : "Create an account"}
        </button>
      </form>
    </main>
  );
}
