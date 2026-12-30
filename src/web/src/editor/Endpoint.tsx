import { msg } from "../i18n";
import { Icon } from "../icons";
import "./endpoint-layout.css";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { type FormEvent, useEffect, useId, useRef, useState } from "react";
import { useAccount } from "../App";
import { api, type Endpoint, type Predicted } from "../api";
import { useApi, useFlowPlace } from "../where";
import { type Cell, formatValue, imageOf, parseCell } from "../graph";
import { exampleOf, type Language, LANGUAGES } from "../requests";
import { errorText, FormDialog, Tabs, useToast } from "../ui";
import { EndpointVersions } from "./EndpointVersions";
import { IMAGE_FILES, ImagePreview } from "./InferenceNodes";
import type { WorkflowStore } from "./useWorkflow";

const STATES: Record<Endpoint["state"], { word: string; look: string }> = {
  ready: { get word() { return msg.endpoint.ready; }, look: "completed" },
  loading: { get word() { return msg.endpoint.loadingTheModel; }, look: "running" },
  failed: { get word() { return msg.endpoint.failed; }, look: "failed" },
  stopped: { get word() { return msg.endpoint.stopped; }, look: "" },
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
  return useFlowPlace().isHere ? msg.endpoint.onThisComputer : msg.endpoint.thatReachTheServer;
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
        {data === undefined && !error && <p className="hint">{msg.endpoint.opening}</p>}
        {data === null && (
          <section>
            <h2>{msg.endpoint.notPublishedYet}</h2>
            <p>{msg.endpoint.publishTheFlowTo(reach)}</p>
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
            {endpoint.version ? msg.endpoint.version(endpoint.version) : msg.endpoint.noVersion}{" "}
            <span className={`run-word ${state.look}`} role="status">
              {state.word}
            </span>
          </h2>
          <button className={`button ${endpoint.running ? "" : "primary"}`} disabled={busy} onClick={() => void turn(!endpoint.running)}>
            {endpoint.running ? msg.endpoint.stop : msg.endpoint.start}
          </button>
        </div>
        {endpoint.problem && (
          <p className="error" role="alert">
            {endpoint.problem}
          </p>
        )}
        <p className="hint">{isHere ? msg.endpoint.itAnswersProgramsOn : msg.endpoint.itAnswersProgramsThat}</p>
        <div className="endpoint-address">
          <Copied label={msg.endpoint.address} value={addressOf(endpoint.path)} />
          <button className="button quiet" onClick={() => setDialog("rename")}>
            <Icon name="pencil" />
            {msg.endpoint.rename}
          </button>
        </div>
        <div className="section-title">
          <p>
            <strong>{msg.endpoint.key}</strong>
            <br />
            <span className="hint">{msg.endpoint.aiNoDoesntKeep}</span>
          </p>
          <button className="button quiet" onClick={() => setDialog("key")}>
            {msg.endpoint.makeANewKey}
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
          title={msg.endpoint.renameTheEndpoint}
          submit={msg.endpoint.rename}
          onClose={() => setDialog(null)}
          onSubmit={({ name = "" }) => change({ name: name.trim() })}
        >
          <label className="field">
            {msg.endpoint.nameInTheAddress}
            <input name="name" required autoFocus maxLength={60} pattern="[a-z0-9]+(-[a-z0-9]+)*" defaultValue={endpoint.name}
              title={msg.endpoint.smallEnglishLettersAnd} />
            <small>{msg.endpoint.smallEnglishLettersAnd2}</small>
          </label>
          <p>{msg.endpoint.programsThatUseThe}</p>
        </FormDialog>
      )}
      {dialog === "key" && (
        <FormDialog
          title={msg.endpoint.makeANewKey2}
          submit={msg.endpoint.makeANewKey}
          danger
          onClose={() => setDialog(null)}
          onSubmit={async () => setKey((await api.newEndpointKey(id)).key)}
        >
          <p>{msg.endpoint.theKeyYouHave}</p>
        </FormDialog>
      )}
      {key && <KeyDialog title={msg.endpoint.newKey} secret={key} onClose={() => setKey("")} />}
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
          throw new Error(msg.endpoint.mustBeANumber(c.name));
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
      <h2>{msg.endpoint.tryIt}</h2>
      <form onSubmit={send} onChange={() => { revision.current++; setAnswer(undefined); setError(""); }}>
        {image && (
          <label className="field">
            {msg.endpoint.image}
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
            {!file && <small>{msg.endpoint.thisIsTheSample}</small>}
          </label>
        )}
        {!image && <div className="try-columns">
          {endpoint.columns.map((c, i) => (
            <label key={c.name} className="field">
              <span dir="auto">{c.name}</span>
              <input name={String(i)} dir="auto" placeholder={msg.endpoint.missing} defaultValue={endpoint.sample[i] ?? ""}
                inputMode={c.type === "number" ? "decimal" : undefined} />
            </label>
          ))}
        </div>}
        <button className="button primary" disabled={busy || !endpoint.running}>
          {busy ? msg.endpoint.waitingForTheAnswer : msg.endpoint.send}
        </button>
        {!endpoint.running && <span className="hint"> {msg.endpoint.startTheEndpointTo}</span>}
      </form>
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
      {answer && (
        <div role="status">
          <p className="hint">{msg.endpoint.answeredInMs(answer.ms)}</p>
          <pre dir="ltr" tabIndex={0}>{JSON.stringify(answer.made, null, 2)}</pre>
          <p>{msg.endpoint.sent} {answer.sent instanceof File ? answer.sent.name : answer.sent.map((value, i) => `${endpoint.columns[i]?.name}: ${value === null ? "missing" : formatValue(value)}`).join(", ")}</p>
          {!answer.sample ? (
            <SaveExample id={id} made={answer.made} sent={answer.sent} />
          ) : (
            <p className="hint">
              {msg.endpoint.thisIsTheSample2}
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
  if (state === "saved") return <p className="hint">{msg.endpoint.savedToTheExamples}</p>;
  return (
    <form className="save-example" onSubmit={save} onChange={() => setError("")}>
      <div className="with-action">
        <label className="field">
          <span>{msg.endpoint.rightAnswer}</span>
          {data.classes ? (
            <select name="answer" dir="auto" defaultValue={data.classes.includes(said) ? said : ""} required>
              {!data.classes.includes(said) && <option value="">{msg.endpoint.chooseOne}</option>}
              {data.classes.map((c) => (
                <option key={c}>{c}</option>
              ))}
            </select>
          ) : (
            <input name="answer" inputMode="decimal" required defaultValue={String(given?.value ?? "")} />
          )}
        </label>
        <button className="button" disabled={state === "busy"}>
          {state === "busy" ? msg.endpoint.saving : msg.endpoint.saveAsExample}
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
        <h2>{msg.endpoint.useItFromA}</h2>
        <button className="button quiet" onClick={() => void copy()}>
          {copied ? msg.endpoint.copied : msg.endpoint.copy}
        </button>
      </div>
      <Tabs label={msg.endpoint.language} items={LANGUAGES} value={language} onChange={setLanguage}>
      <label><input type="checkbox" checked={wrap} onChange={(e) => setWrap(e.target.checked)} /> {msg.endpoint.wrapLines}</label>
      <pre className={wrap ? "wrap-code" : undefined} dir="ltr" tabIndex={0}>{text}</pre>
      </Tabs>
      {failed && <p role="alert">{msg.endpoint.copyFailedSelectThe}</p>}
      <p className="hint">{msg.endpoint.putYourKeyIn} {imageOf(endpoint.columns)
        ? msg.endpoint.toSendSeveralImages
        : msg.endpoint.upTo1000}</p>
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
              ? msg.endpoint.programsCanNowAsk(reach, isHere ? msg.endpoint.whileAiNoIs : "")
              : msg.endpoint.itIsStoppedBecause}
          </p>
          <Copied label={msg.endpoint.address} value={addressOf(props.endpoint.path)} />
        </>
      )}
      <Copied label={msg.endpoint.key} value={props.secret} />
      <p className="todo-text">{msg.endpoint.copyTheKeyNow}</p>
      <div className="dialog-actions">
        <button className="button primary" onClick={props.onClose}>
          {msg.endpoint.done}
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
        <button type="button" className="button" aria-label={msg.endpoint.copy2(label.toLowerCase())}
          onClick={() => {
            input.current!.select();
            void copy();
          }}
        >
          {copied ? msg.endpoint.copied : msg.endpoint.copy}
        </button>
      </span>
      {label === "Address" && <span className="address-full" dir="ltr">{value}</span>}
      {failed && <small role="alert">{msg.endpoint.copyFailedSelectThe}</small>}
    </label>
  );
}
