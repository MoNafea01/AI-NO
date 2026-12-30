import { type FormEvent, type ReactNode, useState } from "react";
import { type AccountName, api, type NewAccount, type Recovery } from "./api";
import { errorText, Mark } from "./ui";

export type SignInMode = "in" | "up" | "forgot";

/** Where the accounts are: the server of this page, or the one that this computer signs in to. */
export interface Accounts {
  signIn: (email: string, password: string) => Promise<unknown>;
  signUp: (account: NewAccount) => Promise<unknown>;
  question: (email: string) => Promise<{ question: string }>;
  /** Signs in too. */
  reset: (email: string, answer: string, password: string) => Promise<unknown>;
}

const QUESTIONS = [
  "What was the name of your first pet?",
  "What town were you born in?",
  "What was the name of your first school?",
  "Who was your best friend as a child?",
];
const OWN = "own";

export const modeTitle = { in: "Sign in", up: "Create an account", forgot: "Choose a new password" };

/** The name that ``NameFields`` asked for. */
export const nameIn = (text: (field: string) => string): AccountName => ({
  first_name: text("first-name").trim(),
  last_name: text("last-name").trim() || null,
});

/** What ``RecoveryFields`` asked for. */
export const recoveryIn = (text: (field: string) => string): Recovery => ({
  recovery_question: text("question") === OWN ? text("own-question") : text("question"),
  recovery_answer: text("answer"),
});

/** A question that only the owner of the account can answer. */
export function RecoveryFields({ label }: { label: string }) {
  const [picked, setPicked] = useState(QUESTIONS[0]!);
  return (
    <>
      <label className="field">
        {label}
        <select name="question" value={picked} onChange={(e) => setPicked(e.target.value)}>
          {QUESTIONS.map((q) => (
            <option key={q}>{q}</option>
          ))}
          <option value={OWN}>My own question…</option>
        </select>
      </label>
      {picked === OWN && (
        <label className="field">
          Your question
          <input name="own-question" dir="auto" minLength={5} maxLength={200} required autoFocus />
        </label>
      )}
      <label className="field">
        Answer
        <input name="answer" dir="auto" autoComplete="off" minLength={2} maxLength={200} required />
        <small>It opens your account, so pick one that others can't guess or look up. It can be made up.</small>
      </label>
    </>
  );
}

export function NewPassword({ label }: { label: string }) {
  return (
    <label className="field">
      {label}
      <input name="password" type="password" autoComplete="new-password" minLength={8} required />
      <small>At least 8 characters</small>
    </label>
  );
}

export function NameFields({ now }: { now?: Partial<AccountName> }) {
  return (
    <div className="name-fields">
      <label className="field">
        First name
        {/* The pattern refuses a name of spaces alone. */}
        <input name="first-name" dir="auto" autoComplete="given-name" pattern=".*\S.*" title="Your first name" maxLength={50} defaultValue={now?.first_name ?? ""} required autoFocus={!now?.first_name} />
      </label>
      <label className="field">
        Last name (optional)
        <input name="last-name" dir="auto" autoComplete="family-name" maxLength={50} defaultValue={now?.last_name ?? ""} />
      </label>
    </div>
  );
}

/** Signs in, makes a new account, or replaces a forgotten password. */
export function Credentials(props: {
  mode: SignInMode;
  onMode: (mode: SignInMode) => void;
  accounts: Accounts;
  onDone: () => void;
  onCancel?: () => void;
  children: ReactNode;
}) {
  const { mode, accounts } = props;
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  /** The question of the account whose password was forgotten. */
  const [asked, setAsked] = useState<string | null>(null);

  function go(next: SignInMode) {
    props.onMode(next);
    setError("");
    setAsked(null);
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const text = (name: string) => String(form.get(name) ?? "");
    setBusy(true);
    setError("");
    try {
      if (mode === "forgot" && asked === null) {
        setAsked((await accounts.question(text("email"))).question);
        setBusy(false);
        return;
      }
      if (mode === "forgot") await accounts.reset(text("email"), text("answer"), text("password"));
      else if (mode === "in") await accounts.signIn(text("email"), text("password"));
      else {
        await accounts.signUp({
          ...nameIn(text),
          ...recoveryIn(text),
          email: text("email"),
          password: text("password"),
        });
      }
      props.onDone();
    } catch (e) {
      setError(errorText(e));
      setBusy(false);
    }
  }

  const isNew = mode !== "in";
  const asksPassword = mode !== "forgot" || asked !== null;
  return (
    <form onSubmit={submit}>
      {props.children}
      {mode === "up" && <NameFields />}
      <label className="field">
        Email
        <input name="email" type="email" autoComplete="username" required autoFocus={mode !== "up"} readOnly={asked !== null} />
      </label>
      {asked !== null && (
        <label className="field">
          <span dir="auto">{asked}</span>
          <input name="answer" autoComplete="off" maxLength={200} required autoFocus />
        </label>
      )}
      {asksPassword &&
        (isNew ? (
          <NewPassword key={mode} label={mode === "forgot" ? "New password" : "Password"} />
        ) : (
          <label className="field">
            Password
            <input name="password" type="password" autoComplete="current-password" required />
          </label>
        ))}
      {mode === "up" && <RecoveryFields label="If you forget your password, ask me" />}
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
      <button className="button primary" disabled={busy}>
        {mode === "in" ? "Sign in" : mode === "up" ? "Create account" : asked === null ? "Continue" : "Save and sign in"}
      </button>
      {props.onCancel && (
        <button type="button" className="button quiet" disabled={busy} onClick={props.onCancel}>
          Cancel
        </button>
      )}
      {mode === "in" && (
        <button type="button" className="link" disabled={busy} onClick={() => go("forgot")}>
          I forgot my password
        </button>
      )}
      <button type="button" className="link" disabled={busy} onClick={() => go(mode === "in" ? "up" : "in")}>
        {mode === "in" ? "Create an account" : mode === "up" ? "I already have an account" : "Back to sign in"}
      </button>
    </form>
  );
}

const here: Accounts = {
  signIn: api.login,
  async signUp(account) {
    await api.register(account);
    await api.login(account.email, account.password);
  },
  question: api.recoveryQuestion,
  async reset(email, answer, password) {
    await api.resetPassword(email, answer, password);
    await api.login(email, password);
  },
};

export function Login({ onSignedIn }: { onSignedIn: () => void }) {
  const [mode, setMode] = useState<SignInMode>("in");
  const text = {
    in: "Sign in to your workflows.",
    up: "Create an account to build workflows.",
    forgot: "Answer your question to choose a new password.",
  };
  return (
    <main className="login">
      <Credentials mode={mode} onMode={setMode} accounts={here} onDone={onSignedIn}>
        <h1>
          <Mark /> AI-NO
        </h1>
        <p>{text[mode]}</p>
      </Credentials>
    </main>
  );
}
