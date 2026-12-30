import "./endpoint-layout.css";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { type FormEvent, useEffect, useId, useRef, useState } from "react";
import { useAccount } from "../App";
import { api, type Endpoint, type Predicted } from "../api";
import { useApi, useFlowPlace } from "../where";
import { type Cell, formatValue, imageOf, parseCell } from "../graph";
import { exampleOf, type Language, LANGUAGES } from "../requests";
import { errorText, FormDialog, useToast } from "../ui";
import { EndpointVersions } from "./EndpointVersions";
import { IMAGE_FILES, ImagePreview } from "./InferenceNodes";
import type { WorkflowStore } from "./useWorkflow";

const STATES: Record<Endpoint["state"], { word: string; look: string }> = {
  ready: { word: "Ready", look: "completed" },
  loading: { word: "Loading the model…", look: "running" },
  failed: { word: "Failed", look: "failed" },
  stopped: { word: "Stopped", look: "" },
};

/** The whole address of an endpoint: of this page, or of the server that has the flow. */
function useAddress() {
  const { isLocal } = useAccount();
  const { isHere } = useFlowPlace();
  const server = useQuery({ queryKey: ["account"], queryFn: api.account, enabled: isLocal && !isHere }).data?.server;
  const place = isLocal && !isHere ? (server ?? "").replace(/\/+$/, "") : window.location.origin;
  // By number: on Windows, a program that asks "localhost" can wait two seconds for each answer.
  return (path: string) => place.replace("//localhost", "//127.0.0.1") + path;
}

/** Which programs can ask, after "Programs" or "programs". */
function useReach() {
  return useFlowPlace().isHere ? " on this computer" : " that reach the server";
}

/** Where other programs reach an inference flow, and a way to try that. */
export function EndpointPage({ id, name, store }: { id: string; name: string; store: WorkflowStore }) {
  const api = useApi();
  const reach = useReach();
  const { data, error } = useQuery({
    queryKey: ["endpoint", id],
    queryFn: () => api.endpoint(id),
    staleTime: 0,
    refetchInterval: (query) => (query.state.data?.state === "loading" ? 1000 : false),
  });
  return (
    <main className="endpoint">
      <div>
        {error && (
          <p className="error" role="alert">
            {errorText(error)}
          </p>
        )}
        {data === undefined && !error && <p className="hint">Opening…</p>}
        {data === null && (
          <section>
            <h2>Not published yet</h2>
            <p>Publish the flow to get an address and a key. Other programs{reach} can then ask it for answers.</p>
          </section>
        )}
        {data && <Details id={id} endpoint={data} />}
        {data && <EndpointVersions id={id} name={name} endpoint={data} store={store} />}
      </div>
    </main>
  );
}

function Details({ id, endpoint }: { id: string; endpoint: Endpoint }) {
  const api = useApi();
  const queryClient = useQueryClient();
  const toast = useToast();
  const [busy, setBusy] = useState(false);
  const [dialog, setDialog] = useState<"rename" | "key" | null>(null);
  const [key, setKey] = useState("");
  const state = STATES[endpoint.state];
  const { isHere } = useFlowPlace();
  const addressOf = useAddress();

  async function change(what: { name?: string; running?: boolean }) {
    queryClient.setQueryData(["endpoint", id], await api.updateEndpoint(id, what));
    void queryClient.invalidateQueries({ queryKey: ["inference"] });
  }
  async function turn(running: boolean) {
    setBusy(true);
    try {
      await change({ running });
    } catch (e) {
      toast(errorText(e), { tone: "bad" });
    }
    setBusy(false);
  }

  return (
    <>
      <section>
        <div className="section-title">
          <h2>
            {endpoint.version ? `Version ${endpoint.version}` : "No version"}{" "}
            <span className={`run-word ${state.look}`} role="status">
              {state.word}
            </span>
          </h2>
          <button className={`button ${endpoint.running ? "" : "primary"}`} disabled={busy} onClick={() => void turn(!endpoint.running)}>
            {endpoint.running ? "Stop" : "Start"}
          </button>
        </div>
        {endpoint.problem && (
          <p className="error" role="alert">
            {endpoint.problem}
          </p>
        )}
        <p className="hint">{isHere ? "It answers programs on this computer, while AI-NO is open." : "It answers programs that reach the server, also while AI-NO is closed here."}</p>
        <div className="endpoint-address">
          <Copied label="Address" value={addressOf(endpoint.path)} />
          <button className="button quiet" onClick={() => setDialog("rename")}>
            Rename
          </button>
        </div>
        <div className="section-title">
          <p>
            <strong>Key</strong>
            <br />
            <span className="hint">AI-NO doesn't keep it, so it can't be shown again.</span>
          </p>
          <button className="button quiet" onClick={() => setDialog("key")}>
            Make a new key
          </button>
        </div>
      </section>
      {endpoint.columns.length > 0 && (
        <>
          <TryIt key={`${endpoint.version}`} id={id} endpoint={endpoint} />
          <Examples endpoint={endpoint} />
        </>
      )}
      {dialog === "rename" && (
        <FormDialog
          title="Rename the endpoint"
          submit="Rename"
          onClose={() => setDialog(null)}
          onSubmit={({ name = "" }) => change({ name: name.trim() })}
        >
          <label className="field">
            Name in the address
            <input name="name" required autoFocus maxLength={60} pattern="[a-z0-9]+(-[a-z0-9]+)*" defaultValue={endpoint.name}
              title="Small English letters and numbers, with - between words" />
            <small>Small English letters and numbers, with - between words.</small>
          </label>
          <p>Programs that use the address now must be given the new one.</p>
        </FormDialog>
      )}
      {dialog === "key" && (
        <FormDialog
          title="Make a new key?"
          submit="Make a new key"
          danger
          onClose={() => setDialog(null)}
          onSubmit={async () => setKey((await api.newEndpointKey(id)).key)}
        >
          <p>The key you have now stops working at once. Programs that use it must be given the new one.</p>
        </FormDialog>
      )}
      {key && <KeyDialog title="New key" secret={key} onClose={() => setKey("")} />}
    </>
  );
}

function TryIt({ id, endpoint }: { id: string; endpoint: Endpoint }) {
  const api = useApi();
  const [answer, setAnswer] = useState<{ made: Predicted; sent: Cell[] | File; sample: boolean; ms: number }>();
  const revision = useRef(0);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const image = imageOf(endpoint.columns);
  const [file, setFile] = useState<{ file: File; src: string }>();
  useEffect(() => () => URL.revokeObjectURL(file?.src ?? ""), [file]);

  const isSample = (row: Cell[]) => row.every((value, i) => value === (endpoint.sample[i] ?? null));

  async function send(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const values = new FormData(event.currentTarget);
    setError("");
    setAnswer(undefined);
    let row = endpoint.sample;
    try {
      if (!image) row = endpoint.columns.map((c, i) => {
        try {
          return parseCell(String(values.get(String(i)) ?? ""), c.type);
        } catch {
          throw new Error(`${c.name} must be a number`);
        }
      });
    } catch (e) {
      return setError(errorText(e));
    }
    setBusy(true);
    const request = ++revision.current;
    const started = performance.now();
    try {
      const made = await (file ? api.tryEndpointImage(id, file.file) : api.tryEndpoint(id, [row]));
      if (request === revision.current) setAnswer({ made, sent: file?.file ?? row, sample: !file && isSample(row), ms: Math.round(performance.now() - started) });
    } catch (e) {
      if (request === revision.current) setError(errorText(e));
    }
    setBusy(false);
  }

  return (
    <section>
      <h2>Try it</h2>
      <form onSubmit={send} onChange={() => { revision.current++; setAnswer(undefined); setError(""); }}>
        {image && (
          <label className="field">
            Image
            <ImagePreview src={file?.src ?? (endpoint.sample[0] ? `data:image/jpeg;base64,${endpoint.sample[0]}` : "")} />
            <input
              type="file"
              accept={IMAGE_FILES}
              onChange={(e) => {
                const chosen = e.target.files?.[0];
                setFile(chosen && { file: chosen, src: URL.createObjectURL(chosen) });
                setAnswer(undefined);
              }}
            />
            {!file && <small>This is the sample of the flow. Choose another image to try.</small>}
          </label>
        )}
        {!image && <div className="try-columns">
          {endpoint.columns.map((c, i) => (
            <label key={c.name} className="field">
              <span dir="auto">{c.name}</span>
              <input name={String(i)} dir="auto" placeholder="Missing" defaultValue={endpoint.sample[i] ?? ""}
                inputMode={c.type === "number" ? "decimal" : undefined} />
            </label>
          ))}
        </div>}
        <button className="button primary" disabled={busy || !endpoint.running}>
          {busy ? "Waiting for the answer…" : "Send"}
        </button>
        {!endpoint.running && <span className="hint"> Start the endpoint to try it.</span>}
      </form>
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
      {answer && (
        <div role="status">
          <p className="hint">Answered in {answer.ms} ms</p>
          <pre dir="ltr" tabIndex={0}>{JSON.stringify(answer.made, null, 2)}</pre>
          <p>Sent: {answer.sent instanceof File ? answer.sent.name : answer.sent.map((value, i) => `${endpoint.columns[i]?.name}: ${value === null ? "missing" : formatValue(value)}`).join(", ")}</p>
          {!answer.sample ? (
            <SaveExample id={id} made={answer.made} sent={answer.sent} />
          ) : (
            <p className="hint">
              This is the sample of the flow, which the model may have seen in its training. Try something else to save it as
              an example.
            </p>
          )}
        </div>
      )}
    </section>
  );
}

/** Keeps what was just tried, with the answer that is right, for the versions to come. */
function SaveExample({ id, made, sent }: { id: string; made: Predicted; sent: Cell[] | File }) {
  const api = useApi();
  const queryClient = useQueryClient();
  const { data, error: unknown } = useQuery({
    queryKey: ["right-answers", id, made.version],
    queryFn: () => api.rightAnswers(id),
    staleTime: Infinity,
    retry: false,
  });
  const [state, setState] = useState<"" | "busy" | "saved">("");
  const [error, setError] = useState("");
  const [given] = made.predictions;
  const said = given?.name || formatValue(given?.value);

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const answer = String(new FormData(event.currentTarget).get("answer") ?? "");
    setError("");
    setState("busy");
    try {
      await api.addTriedExample(id, sent, answer);
      setState("saved");
      void queryClient.invalidateQueries({ queryKey: ["examples", id] });
      void queryClient.invalidateQueries({ queryKey: ["tried", id] });
    } catch (e) {
      setError(errorText(e));
      setState("");
    }
  }

  if (unknown || !data) return null;
  if (state === "saved") return <p className="hint">Saved to the Examples tab. The next versions are tried with it.</p>;
  return (
    <form className="save-example" onSubmit={save} onChange={() => setError("")}>
      <div className="with-action">
        <label className="field">
          <span>Right answer</span>
          {data.classes ? (
            <select name="answer" dir="auto" defaultValue={data.classes.includes(said) ? said : ""} required>
              {!data.classes.includes(said) && <option value="">Choose one</option>}
              {data.classes.map((c) => (
                <option key={c}>{c}</option>
              ))}
            </select>
          ) : (
            <input name="answer" inputMode="decimal" required defaultValue={String(given?.value ?? "")} />
          )}
        </label>
        <button className="button" disabled={state === "busy"}>
          {state === "busy" ? "Saving…" : "Save as example"}
        </button>
      </div>
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
    </form>
  );
}

function Examples({ endpoint }: { endpoint: Endpoint }) {
  const addressOf = useAddress();
  const [language, setLanguage] = useState<Language>("Python");
  const text = exampleOf(language, addressOf(endpoint.path), endpoint.columns, endpoint.sample);
  const { copied, failed, copy } = useCopy(text);
  const [wrap, setWrap] = useState(false);
  return (
    <section>
      <div className="section-title">
        <h2>Use it from a program</h2>
        <button className="button quiet" onClick={() => void copy()}>
          {copied ? "Copied" : "Copy"}
        </button>
      </div>
      <div className="tabs" role="tablist" aria-label="Language">
        {LANGUAGES.map((l) => (
          <button key={l} role="tab" aria-selected={l === language} onClick={() => setLanguage(l)}>
            {l}
          </button>
        ))}
      </div>
      <label><input type="checkbox" checked={wrap} onChange={(e) => setWrap(e.target.checked)} /> Wrap lines</label>
      <pre className={wrap ? "wrap-code" : undefined} dir="ltr" tabIndex={0}>{text}</pre>
      {failed && <p role="alert">Copy failed. Select the text and copy it manually.</p>}
      <p className="hint">Put your key in place of YOUR_KEY. {imageOf(endpoint.columns)
        ? "To send several images at once, send them as the files of a form (form-data)."
        : "Up to 1,000 rows can be sent at once."}</p>
    </section>
  );
}

/** Shows a key for the only time. */
export function KeyDialog(props: { title: string; endpoint?: Endpoint; secret: string; onClose: () => void }) {
  const ref = useRef<HTMLDialogElement>(null);
  const titleId = useId();
  const reach = useReach();
  const { isHere } = useFlowPlace();
  const addressOf = useAddress();
  useEffect(() => ref.current?.showModal(), []);
  return (
    <dialog ref={ref} className="dialog" aria-labelledby={titleId} onClose={props.onClose}>
      <h2 id={titleId}>{props.title}</h2>
      {props.endpoint && (
        <>
          <p>
            {props.endpoint.running
              ? `Programs${reach} can now ask this flow for answers${isHere ? ", while AI-NO is open" : ""}.`
              : "It is stopped, because you have as many endpoints running as the server allows. Stop another one, then start this one."}
          </p>
          <Copied label="Address" value={addressOf(props.endpoint.path)} />
        </>
      )}
      <Copied label="Key" value={props.secret} />
      <p className="todo-text">Copy the key now. It is not shown again.</p>
      <div className="dialog-actions">
        <button className="button primary" onClick={props.onClose}>
          Done
        </button>
      </div>
    </dialog>
  );
}

function useCopy(value: string) {
  const [copied, setCopied] = useState("");
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    if (!copied) return;
    const timer = window.setTimeout(() => setCopied(""), 3000);
    return () => window.clearTimeout(timer);
  }, [copied]);
  const copy = async () => {
    setCopied("");
    setFailed(false);
    try {
      await navigator.clipboard.writeText(value);
      setCopied(value);
    } catch {
      setFailed(true);
    }
  };
  return { copied: copied === value && !!copied, failed, copy };
}

function Copied({ label, value }: { label: string; value: string }) {
  const input = useRef<HTMLInputElement>(null);
  const { copied, failed, copy } = useCopy(value);
  return (
    <label className="field">
      {label}
      <span className="copied">
        <input ref={input} readOnly value={value} onFocus={(e) => e.target.select()} />
        <button type="button" className="button" aria-label={`Copy ${label.toLowerCase()}`}
          onClick={() => {
            input.current!.select();
            void copy();
          }}
        >
          {copied ? "Copied" : "Copy"}
        </button>
      </span>
      {label === "Address" && <span className="address-full" dir="ltr">{value}</span>}
      {failed && <small role="alert">Copy failed. Select the text and copy it manually.</small>}
    </label>
  );
}
