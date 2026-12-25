import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { api, type Example, type Tried } from "../api";
import { formatValue, imageOf, requestOf } from "../graph";
import {
  addedText,
  byAnswer,
  changesByAnswer,
  type ByAnswer,
  filtered,
  type Filter,
  gotWorse,
  insteadText,
  namesIn,
  offText,
  scoreText,
  seenText,
  worstFirst,
} from "../golden";
import { errorText, FormDialog, useToast } from "../ui";
import type { WorkflowStore } from "./useWorkflow";

const SHOWN = 24;
const ANSWERS_SHOWN = 10;
/** A larger table cannot be read. */
const MOST_IN_TABLE = 15;

/** The examples of an inference flow, and how it does with them. */
export function ExamplesPage({ id, store }: { id: string; store: WorkflowStore }) {
  const queryClient = useQueryClient();
  const toast = useToast();
  const [adding, setAdding] = useState(false);
  const [taking, setTaking] = useState(false);
  const [clearing, setClearing] = useState(false);
  const [more, setMore] = useState(false);
  const [filter, setFilter] = useState<Filter>({});
  const listed = useRef<HTMLElement>(null);
  const examples = useQuery({ queryKey: ["examples", id], queryFn: () => api.examples(id), staleTime: 0 });
  const all = examples.data;
  // Asked again each time the page opens, as the answers are those of the canvas.
  const tried = useQuery({
    queryKey: ["tried", id],
    queryFn: async () => {
      await store.settled();
      return api.tryExamples(id);
    },
    enabled: !!all?.length,
    gcTime: 0,
    retry: false,
    refetchOnWindowFocus: false,
  });
  const request = store.nodes?.find((n) => n.node_name === "inference_request");
  const image = !!request && !!imageOf(requestOf(request.params).columns);
  const changed = () => {
    void queryClient.invalidateQueries({ queryKey: ["examples", id] });
    void queryClient.invalidateQueries({ queryKey: ["tried", id] });
    void queryClient.invalidateQueries({ queryKey: ["inference-versions", id] });
  };

  async function remove(example: Example) {
    try {
      await api.deleteExample(id, example.id);
      changed();
    } catch (e) {
      toast(errorText(e), { tone: "bad" });
    }
  }

  const answers = tried.isFetching ? undefined : tried.data;
  const groups = answers ? byAnswer(answers) : [];
  const ordered = worstFirst(filtered(all ?? [], answers, filter), answers);
  const show = (next: Filter, scroll = false) => {
    setFilter(next);
    setMore(false);
    if (scroll) listed.current?.scrollIntoView({ block: "start" });
  };
  const list = more ? ordered : ordered.slice(0, SHOWN);
  return (
    <main className="endpoint examples">
      <div>
        <section>
          <div className="section-title">
            <h2>Examples</h2>
            <div className="section-actions">
              <button className="button" disabled={!store.nodes} onClick={() => setTaking(true)}>
                Take from training
              </button>
              <button className="button primary" disabled={!store.nodes} onClick={() => setAdding(true)}>
                Add examples
              </button>
            </div>
          </div>
          <p>
            {image ? "Images" : "Rows"} whose right answer you know. Each time you publish, AI-NO tries the new version with them
            and tells you if it does worse than the one in use.
          </p>
          <p className="hint">Use examples that the model was not trained on. With those it has seen, it looks better than it is.</p>
          {examples.error && (
            <p className="error" role="alert">
              {errorText(examples.error)}
            </p>
          )}
          {!!all?.length && (
            <div role="status">
              {tried.isFetching && <p className="hint">Trying the flow with {all.length} examples…</p>}
              {!tried.isFetching && tried.error && <p className="error">{errorText(tried.error)}</p>}
              {answers?.problem && <p className="error">The examples could not be tried. {answers.problem}</p>}
              {answers?.now && <Scores tried={answers} now="The flow as it is now" />}
              {answers && offText(answers) && <p>{offText(answers)}</p>}
            </div>
          )}
        </section>
        {groups.length > 0 && <Answers groups={groups} filter={filter} onFilter={(f) => show(f, true)} />}
        {!!all?.length && (
          <section ref={listed}>
            <div className="section-title">
              <h2>{all.length === 1 ? "1 example" : `${all.length} examples`}</h2>
              <button className="button quiet" onClick={() => setClearing(true)}>
                Delete all
              </button>
            </div>
            {groups.length > 0 && (
              <div className="example-filter" role="group" aria-label="Which examples to show">
                <button className="button quiet" aria-pressed={!filter.wrong && filter.wanted === undefined} onClick={() => show({})}>
                  All
                </button>
                <button
                  className="button quiet"
                  aria-pressed={!!filter.wrong && filter.wanted === undefined}
                  onClick={() => show({ wrong: true })}
                >
                  Wrong
                </button>
                {filter.wanted !== undefined && (
                  <span dir="auto">
                    {filter.said === undefined ? filter.wanted : `${filter.wanted}, answered ${filter.said}`}: {ordered.length}
                  </span>
                )}
              </div>
            )}
            {!ordered.length && <p>{filter.wrong ? "None of them is wrong." : "There are none like this now."}</p>}
            <ul className={all.some((e) => !e.row) ? "example-list images" : "example-list"}>
              {list.map((e) => (
                <Row key={e.id} id={id} example={e} tried={answers} onDelete={() => void remove(e)} />
              ))}
            </ul>
            {!more && ordered.length > SHOWN && (
              <button className="button" onClick={() => setMore(true)}>
                Show all {ordered.length}
              </button>
            )}
          </section>
        )}
      </div>
      {adding && (
        <AddDialog
          id={id}
          image={image}
          store={store}
          onClose={() => setAdding(false)}
          onAdded={(text) => {
            toast(text);
            changed();
          }}
        />
      )}
      {taking && (
        <FormDialog
          title="Take examples from the training?"
          submit="Take examples"
          onClose={() => setTaking(false)}
          onSubmit={async () => {
            await store.settled();
            toast(addedText(await api.addHeldOut(id), image));
            changed();
          }}
        >
          <p>
            AI-NO takes the part of the data that the Train Test Splitter kept apart, with its answers. The model of this flow
            has not seen it.
          </p>
          <p className="hint">
            {image ? "At most 200 images are kept, evenly from the classes." : "At most 1,000 rows are kept."} If you later
            split the data in another way, delete these and take them again.
          </p>
        </FormDialog>
      )}
      {clearing && (
        <FormDialog
          title="Delete all examples?"
          submit="Delete all"
          danger
          onClose={() => setClearing(false)}
          onSubmit={async () => {
            await api.deleteExamples(id);
            changed();
          }}
        >
          <p>Your own files stay as they are. The flow and its versions don't change.</p>
        </FormDialog>
      )}
    </main>
  );
}

/** How it does with each right answer, and what it takes for what. Choosing one shows its examples. */
function Answers({ groups, filter, onFilter }: { groups: ByAnswer[]; filter: Filter; onFilter: (filter: Filter) => void }) {
  const [more, setMore] = useState(false);
  const names = namesIn(groups);
  const rows = [...groups].sort((a, b) => names.indexOf(a.answer) - names.indexOf(b.answer));
  const isShown = (wanted: string, said?: string) => filter.wanted === wanted && filter.said === said;
  return (
    <section>
      <h2>By right answer</h2>
      <p className="hint">The ones it gets wrong most come first. Choose one to see its examples.</p>
      <p className="legend">
        <span>
          <i /> Right
        </span>
        <span>
          <i className="failed" /> Wrong
        </span>
      </p>
      <ul className="by-answer">
        {(more ? groups : groups.slice(0, ANSWERS_SHOWN)).map((g) => (
          <li key={g.answer}>
            <button aria-pressed={isShown(g.answer)} onClick={() => onFilter({ wanted: g.answer })}>
              <strong dir="auto">{g.answer}</strong>
              <div className="parts" aria-hidden="true">
                {g.right > 0 && <i style={{ flex: g.right }} />}
                {g.right < g.total && <i className="failed" style={{ flex: g.total - g.right }} />}
              </div>
              <span>
                {g.right} of {g.total}
              </span>
              {g.instead.length > 0 && <small dir="auto">{insteadText(g)}</small>}
            </button>
          </li>
        ))}
      </ul>
      {!more && groups.length > ANSWERS_SHOWN && (
        <button className="button" onClick={() => setMore(true)}>
          Show all {groups.length}
        </button>
      )}
      {groups.some((g) => g.instead.length) && names.length <= MOST_IN_TABLE && (
        <details className="mixed">
          <summary>Show what it takes for what</summary>
          <p className="hint">Each row is a right answer, and each column is what the flow answered.</p>
          <div className="numbers" tabIndex={0} role="region" aria-label="What it takes for what">
            <table>
              <thead>
                <tr>
                  <th scope="col">Right answer</th>
                  {names.map((n) => (
                    <th key={n} scope="col" dir="auto">
                      {n}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {rows.map((g) => (
                  <tr key={g.answer}>
                    <th scope="row" dir="auto">
                      {g.answer}
                    </th>
                    {names.map((said) => {
                      const right = said === g.answer;
                      const count = right ? g.right : (g.instead.find(([n]) => n === said)?.[1] ?? 0);
                      return (
                        <td key={said}>
                          {count > 0 && (
                            <button
                              className={right ? "right" : undefined}
                              aria-pressed={isShown(g.answer, said)}
                              aria-label={`${g.answer} answered ${said}: ${count}`}
                              onClick={() => onFilter({ wanted: g.answer, said })}
                            >
                              {count}
                            </button>
                          )}
                        </td>
                      );
                    })}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </details>
      )}
    </section>
  );
}

function AddDialog(props: {
  id: string;
  image: boolean;
  store: WorkflowStore;
  onClose: () => void;
  onAdded: (text: string) => void;
}) {
  const [file, setFile] = useState<File | null>(null);
  const { image } = props;
  return (
    <FormDialog
      title="Add examples"
      submit="Add"
      onClose={props.onClose}
      onSubmit={async ({ answer = "" }) => {
        await props.store.settled();
        props.onAdded(addedText(await api.addExamples(props.id, file!, answer.trim()), image));
      }}
    >
      <label className="field">
        {image ? "Zip file" : "Table"}
        <input
          type="file"
          accept={image ? ".zip" : ".csv,.tsv,.xlsx"}
          required
          autoFocus
          onChange={(e) => setFile(e.target.files?.[0] ?? null)}
        />
        <small>
          {image
            ? "With one folder of images for each right answer, such as glass and paper. At most 200 images are kept, evenly from the folders."
            : "A CSV, TSV or Excel file with the columns of the Request, and one more with the right answer. At most 1,000 rows are kept."}
        </small>
      </label>
      {!image && (
        <label className="field">
          Column with the right answer <small>Only if the file has other columns too</small>
          <input name="answer" dir="auto" />
        </label>
      )}
    </FormDialog>
  );
}

function Scores({ tried, now }: { tried: Tried; now: string }) {
  const { before, unseen } = tried;
  const total = tried.now!.total;
  const learned = !!tried.seen || !!before?.seen;
  return (
    <>
      <dl className="scores">
        <div>
          <dt>{now}</dt>
          <dd>{scoreText(tried.now!)}</dd>
          <dd className="hint">{seenText(tried.seen, total)}</dd>
        </div>
        {before && (
          <div>
            <dt>Version {before.number}, in use</dt>
            {before.total === undefined ? (
              <dd className="hint">Could not be tried. {before.problem}</dd>
            ) : (
              <>
                <dd>{scoreText({ ...before, total: before.total })}</dd>
                <dd className="hint">{seenText(before.seen, total)}</dd>
              </>
            )}
          </div>
        )}
      </dl>
      {before?.total !== undefined &&
        learned &&
        (unseen ? (
          <p>
            Compare them with the {unseen.now.total} that neither is known to be trained on: {scoreText(unseen.now)} now, and{" "}
            {scoreText(unseen.before)} with version {before.number}.
          </p>
        ) : (
          <p>Every example was used to train one of the two, so they can't be compared. Add others.</p>
        ))}
      {before && <Changes tried={tried} version={before.number} />}
    </>
  );
}

const CHANGES_SHOWN = 6;

/** The answers that it now gives right more or less often than the version in use. */
function Changes({ tried, version }: { tried: Tried; version: number }) {
  const { changed, same } = changesByAnswer(tried);
  if (!changed.length) return null;
  const shown = changed.slice(0, CHANGES_SHOWN);
  const more = changed.length - shown.length;
  return (
    <div className="changes">
      <h3>What changed since version {version}</h3>
      <ul>
        {shown.map((c) => (
          <li key={c.answer}>
            <strong dir="auto">{c.answer}</strong>
            <span>
              {c.now} of {c.total} right, was {c.before}
            </span>
            <span className={c.now < c.before ? "bad-text" : "ok-text"}>
              {Math.abs(c.now - c.before)} {c.now < c.before ? "fewer" : "more"}
            </span>
          </li>
        ))}
      </ul>
      {(more > 0 || same > 0) && (
        <p className="hint">
          {[more > 0 && `${more} more changed.`, same > 0 && `${same === 1 ? "1 answer does" : `${same} answers do`} as before.`]
            .filter(Boolean)
            .join(" ")}
        </p>
      )}
    </div>
  );
}

/** In the Publish dialog: both scores, and what was right before and is wrong now. */
export function TriedSummary({ id, tried, next }: { id: string; tried: Tried; next: number }) {
  const worse = Object.keys(tried.answers).filter((e) => gotWorse(tried, e));
  const { data } = useQuery({ queryKey: ["examples", id], queryFn: () => api.examples(id), enabled: worse.length > 0 });
  const list = (data ?? []).filter((e) => worse.includes(e.id)).slice(0, 6);
  return (
    <div className="tried">
      <h3>Your {tried.now!.total} examples</h3>
      <Scores tried={tried} now={`Version ${next}`} />
      {worse.length > 0 && (
        <>
          <p>
            {worse.length === 1 ? "1 was right before and is wrong now:" : `${worse.length} were right before and are wrong now:`}
          </p>
          <ul className={list.some((e) => !e.row) ? "example-list images" : "example-list"}>
            {list.map((e) => (
              <Row key={e.id} id={id} example={e} tried={tried} />
            ))}
          </ul>
        </>
      )}
    </div>
  );
}

function Row({ id, example, tried, onDelete }: { id: string; example: Example; tried?: Tried; onDelete?: () => void }) {
  const judged = tried?.answers[example.id];
  const about = example.row
    ? Object.entries(example.row).map(([name, value]) => `${name}: ${value === null ? "missing" : formatValue(value)}`).join(", ")
    : (example.name ?? "Image");
  return (
    <li className={judged?.right === false ? "wrong" : undefined}>
      {!example.row && <Picture id={id} example={example.id} name={about} />}
      <div>
        <strong dir="auto">{formatValue(example.answer)}</strong>
        {judged && (
          <span className={judged.right === undefined ? "" : judged.right ? "ok-text" : "bad-text"} dir="auto">
            {judged.right === true ? "Right" : `Answered ${formatValue(judged.said)}`}
            {judged.off !== undefined && `, off by ${formatValue(judged.off)}`}
            {tried && gotWorse(tried, example.id) && onDelete && ". It was right before"}
          </span>
        )}
        <small dir="auto" title={about}>
          {about}
        </small>
      </div>
      {onDelete && (
        <button className="icon-button" aria-label={`Delete the example ${formatValue(example.answer)}, ${about}`} title="Delete" onClick={onDelete}>
          ×
        </button>
      )}
    </li>
  );
}

/** Loaded once it is on the screen: there can be many, and each is made small first. */
function Picture({ id, example, name }: { id: string; example: string; name: string }) {
  const box = useRef<HTMLDivElement>(null);
  const [seen, setSeen] = useState(false);
  const { data } = useQuery({
    queryKey: ["example-image", example],
    queryFn: () => api.exampleImage(id, example),
    enabled: seen,
    staleTime: Infinity,
    retry: false,
  });
  const [src, setSrc] = useState("");
  useEffect(() => {
    const watch = new IntersectionObserver((entries) => entries.some((e) => e.isIntersecting) && setSeen(true), { rootMargin: "200px" });
    watch.observe(box.current!);
    return () => watch.disconnect();
  }, []);
  useEffect(() => {
    if (!data) return;
    const url = URL.createObjectURL(data);
    setSrc(url);
    return () => URL.revokeObjectURL(url);
  }, [data]);
  return (
    <div className="example-picture" ref={box}>
      {src && <img src={src} alt={name} />}
    </div>
  );
}
