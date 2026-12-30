import { msg } from "../i18n";
import { useQuery } from "@tanstack/react-query";
import { type ReactNode, useState } from "react";
import { Link } from "react-router";
import { type Bar, type Counts, type Monitoring } from "../api";
import { useApi } from "../where";
import { formatValue } from "../graph";
import { answersOf, changesOf, countText, furthest, PERIODS, shareIn, shareText, timeText, whenText } from "../monitoring";
import { errorText } from "../ui";

const ERRORS: Record<string, string> = {
  get wrong() { return msg.monitoring.theRequestWasWrong; },
  get key() { return msg.monitoring.theKeyWasWrong; },
  get stopped() { return msg.monitoring.theEndpointWasStopped; },
  get unavailable() { return msg.monitoring.theModelWasStill; },
  get other() { return msg.monitoring.somethingElseWentWrong; },
};

const percent = (value: number | null) => (value === null ? "–" : `${Math.round(value * 100)}%`);

/** How an endpoint does: how much it is asked, how fast it is, and what it answers. */
export function MonitoringPage({ id }: { id: string }) {
  const api = useApi();
  const [hours, setHours] = useState(24);
  const { data, error } = useQuery({
    queryKey: ["monitoring", id, hours],
    queryFn: () => api.monitoring(id, hours),
    staleTime: 0,
    refetchInterval: 10_000,
  });
  const endpoint = useQuery({ queryKey: ["endpoint", id], queryFn: () => api.endpoint(id) });
  return (
    <main className="endpoint monitoring">
      <div>
        <header>
          <h2>{msg.monitoring.monitoring}</h2>
          <div className="periods" role="group" aria-label={msg.monitoring.period}>
            {PERIODS.map((p) => (
              <button key={p.hours} aria-pressed={p.hours === hours} onClick={() => setHours(p.hours)}>
                {p.name}
              </button>
            ))}
          </div>
        </header>
        {error && (
          <p className="error" role="alert">
            {errorText(error)}
          </p>
        )}
        {!data && !error && <p className="hint" role="status">{msg.monitoring.loadingThisPeriod}</p>}
        {endpoint.error && <p className="error" role="alert">{errorText(endpoint.error)}</p>}
        {data && endpoint.data !== undefined && !data.total.requests && (
          <section>
            <p>{endpoint.data === null ? <>{msg.monitoring.thisFlowHasNot} <Link to="?tab=endpoint">{msg.monitoring.openEndpointSettings}</Link> {msg.monitoring.toPublishIt}</> : msg.monitoring.noProgramAskedThis}</p>
          </section>
        )}
        {data && data.total.requests > 0 && (
          <>
            <Tiles total={data.total} />
            <Charts data={data} />
          </>
        )}
        <p className="hint">
          {msg.monitoring.requestsOfProgramsNot}
        </p>
      </div>
    </main>
  );
}

function Tiles({ total }: { total: Counts }) {
  const tiles: [string, string, string][] = [
    [msg.monitoring.requests, countText(total.requests), total.rows === 1 ? msg.monitoring.n1Answer : msg.monitoring.answers(countText(total.rows))],
    [msg.monitoring.failed, countText(total.failed), msg.monitoring.ofTheRequests(shareText(total.failed, total.requests))],
    [msg.monitoring.usualTime, total.usual_ms === null ? "?" : msg.monitoring.ms(total.usual_ms), msg.monitoring.halfAreFaster],
    [msg.monitoring.slowest5, total.slow_ms === null ? "?" : msg.monitoring.ms(total.slow_ms), msg.monitoring.theyTakeThisLong],
  ];
  return (
    <dl className="scores">
      {tiles.map(([name, value, about]) => (
        <div key={name}>
          <dt>{name}</dt>
          <dd>{value}</dd>
          <dd className="hint">{about}</dd>
        </div>
      ))}
    </dl>
  );
}

function Charts({ data }: { data: Monitoring }) {
  const { bars, step, total, trained, versions } = data;
  const answers = total.mean === null || Object.keys(total.classes).length ? answersOf(total, trained?.classes) : [];
  const learned = (names: string[]) => (trained ? names.reduce((sum, n) => sum + (trained.classes[n] ?? 0), 0) : undefined);
  const far = trained && furthest(total, trained.classes);
  const rows = answers.reduce((sum, a) => sum + a.rows, 0);
  // One scale for all of them, so that they can be compared.
  const largest = Math.max(0, ...answers.flatMap((a) => [learned(a.names) ?? 0, ...bars.map((b) => shareIn(b, a.names) ?? 0)]));
  const errors = Object.entries(total.errors).sort((a, b) => b[1] - a[1]);
  return (
    <div className="charts">
      <section className="wide">
        <h2>{msg.monitoring.requests}</h2>
        <Chart bars={bars} step={step} value={(b) => b.requests} failed={(b) => b.failed} text={countText} name="Requests" />
        {errors.length > 0 && (
          <ul className="error-kinds">
            {errors.map(([kind, count]) => (
              <li key={kind}>
                <strong>{countText(count)}</strong> {ERRORS[kind] ?? ERRORS.other}
              </li>
            ))}
          </ul>
        )}
      </section>
      {total.usual_ms !== null && (
        <section>
          <h2>{msg.monitoring.timeToAnswer}</h2>
          <Chart line bars={bars} step={step} value={(b) => b.usual_ms} second={[msg.monitoring.slowest5, (b) => b.slow_ms]} text={timeText} name="Usual time" />
        </section>
      )}
      {answers.length > 0 && (
        <section>
          <h2>{msg.monitoring.answers2}</h2>
          {far ? (
            <p className="far">
              <strong dir="auto">{far.name}</strong> {msg.monitoring.isOfTheAnswers(percent(far.now), percent(far.then))}
            </p>
          ) : (
            <p className="hint">{msg.monitoring.thePartThatEach}</p>
          )}
          {trained ? (
            <p className="hint"><i className="key-trained" /> {msg.monitoring.itsPartOfThe}</p>
          ) : (
            <p className="hint">
              {msg.monitoring.aiNoDoesNot}
            </p>
          )}
          <ul className="answer-shares">
            {answers.map((a) => (
              <li key={a.label}>
                <div>
                  <strong dir="auto">{a.label}</strong>
                  <span>
                    {shareText(a.rows, rows)}
                    {trained && <small> {msg.monitoring.training(percent(learned(a.names)!))}</small>}
                  </span>
                </div>
                <Chart small bars={bars} step={step} value={(b) => shareIn(b, a.names)} text={percent} name={a.label} most={largest} mark={learned(a.names)} />
              </li>
            ))}
          </ul>
        </section>
      )}
      {total.mean !== null && (
        <section>
          <h2>{msg.monitoring.answers2}</h2>
          <p>
            {msg.monitoring.onAverageFromTo(formatValue(total.mean), formatValue(total.least), formatValue(total.most))}
            {trained?.mean != null && <>{msg.monitoring.theAverageInThe(formatValue(trained.mean))}</>}
          </p>
          <Chart line bars={bars} step={step} value={(b) => b.mean} text={formatValue} name="Average answer" />
        </section>
      )}
      {total.sure !== null && (
        <section>
          <h2>{msg.monitoring.howSureTheModel}</h2>
          <p className="hint">{msg.monitoring.theProbabilityOfThe(percent(total.sure))}</p>
          <Chart line bars={bars} step={step} value={(b) => b.sure} text={percent} name="How sure" most={1} />
        </section>
      )}
      {versions.length > 0 && (
        <section>
          <h2>{msg.monitoring.versions}</h2>
          <Table
            head={[msg.monitoring.version, msg.monitoring.answered, msg.monitoring.usualTime, msg.monitoring.slowest5, ...(total.sure === null ? [] : [msg.monitoring.howSure])]}
            rows={versions.map((v) => [
              String(v.number),
              countText(v.requests),
              timeText(v.usual_ms),
              timeText(v.slow_ms),
              ...(total.sure === null ? [] : [percent(v.sure)]),
            ])}
          />
        </section>
      )}
      <section className="wide">
        <details>
          <summary>{msg.monitoring.showTheNumbersAs}</summary>
          <Table
            head={[msg.monitoring.from, msg.monitoring.requests, msg.monitoring.failed, msg.monitoring.usualTime, ...(total.sure === null ? [] : [msg.monitoring.howSure]), ...answers.map((a) => a.label)]}
            rows={bars.filter((b) => b.requests).map((b) => [
              whenText(b.start, step),
              countText(b.requests),
              countText(b.failed),
              timeText(b.usual_ms),
              ...(total.sure === null ? [] : [percent(b.sure)]),
              ...answers.map((a) => percent(shareIn(b, a.names))),
            ])}
          />
        </details>
      </section>
    </div>
  );
}

const Table = ({ head, rows }: { head: string[]; rows: string[][] }) => (
  <div className="numbers" tabIndex={0}>
    <table>
      <thead>
        <tr>{head.map((h, i) => <th key={i} scope="col" dir="auto">{h}</th>)}</tr>
      </thead>
      <tbody>
        {rows.map((row, r) => (
          <tr key={r}>{row.map((cell, i) => (i ? <td key={i}>{cell}</td> : <th key={i} scope="row">{cell}</th>))}</tr>
        ))}
      </tbody>
    </table>
  </div>
);

/** A line through the middle of each part of the time, with a gap where there was nothing to measure. */
function Line({ values, place, className }: { values: (number | null)[]; place: (v: number) => number; className?: string }) {
  const known = (i: number) => (values[i] ?? null) !== null;
  return (
    <>
      <svg className={className} viewBox={`0 0 ${values.length} 100`} preserveAspectRatio={msg.monitoring.none} aria-hidden="true">
        <path d={values.map((v, i) => (v === null ? "" : `${known(i - 1) ? "L" : "M"}${i + 0.5} ${100 - place(v)}`)).join("")} />
      </svg>
      {values.map((v, i) => // one alone would not be seen
        v !== null && !known(i - 1) && !known(i + 1) ? (
          <i key={i} className={`dot ${className ?? ""}`} style={{ left: `${((i + 0.5) / values.length) * 100}%`, bottom: `${place(v)}%` }} />
        ) : null,
      )}
    </>
  );
}

/** One bar for each part of the time, or a line for what is an average. Null is where nothing was measured. */
function Chart(props: {
  bars: Bar[];
  step: number;
  value: (bar: Bar) => number | null;
  /** The part of the value that went wrong. */
  failed?: (bar: Bar) => number;
  text: (value: number) => string;
  name: string;
  /** The top of the chart, if it is not the highest bar. */
  most?: number;
  small?: boolean;
  /** A value to compare the bars with, as a line across them. */
  mark?: number;
  line?: boolean;
  /** Another line, with its name. */
  second?: [string, (bar: Bar) => number | null];
}) {
  const { bars, step, value, failed, text, name, small, second } = props;
  const [at, setAt] = useState<number | null>(null);
  const values = bars.map(value);
  const others = second ? bars.map(second[1]) : [];
  const known = [...values, ...others].filter((v) => v !== null);
  // Averages can be below zero, and then the bars hang from it.
  const top = props.most ?? Math.max(0, ...known);
  const bottom = Math.min(0, ...known);
  const range = top - bottom || 1;
  const place = (v: number) => ((v - bottom) / range) * 100;
  const changes = changesOf(bars);
  const anyFailed = failed && bars.some((b) => failed(b));
  const tip = at !== null && bars[at];
  const middle = Math.floor(bars.length / 2);

  const line = (label: string, shown: ReactNode, look?: string) => (
    <span>
      {look && <i className={look} />}
      {label} <b>{shown}</b>
    </span>
  );
  return (
    <figure className={small ? "chart small" : "chart"} role="img" aria-label={msg.monitoring.overTimeTheNumbers(name)}>
      {anyFailed && (
        <figcaption>
          <span><i /> {msg.monitoring.answered}</span>
          <span><i className="failed" /> {msg.monitoring.failed}</span>
        </figcaption>
      )}
      {second && (
        <figcaption>
          <span><i className="key" /> {name}</span>
          <span><i className="key second" /> {second[0]}</span>
        </figcaption>
      )}
      {!small && <span className="chart-top">{text(top)}</span>}
      <div className={changes.size ? "plot changed" : "plot"} onPointerLeave={() => setAt(null)}>
        {bars.map((b, i) => {
          const v = values[i] ?? null;
          const bad = failed?.(b) ?? 0;
          const height = (n: number) => `${(Math.abs(n) / range) * 100}%`;
          return (
            <div key={b.start} className={i === at ? "column on" : "column"} onPointerEnter={() => setAt(i)} onPointerDown={() => setAt(i)}>
              {changes.has(i) && <span className="change">{!small && `v${changes.get(i)}`}</span>}
              {!props.line && v !== null && v !== 0 && (
                <div className={v < 0 ? "bar below" : "bar"} style={{ height: height(v), bottom: `${((v < 0 ? v - bottom : -bottom) / range) * 100}%` }}>
                  {bad > 0 && <div className="failed" style={{ height: `${(bad / v) * 100}%` }} />}
                  {bad < v || v < 0 ? <div /> : null}
                </div>
              )}
            </div>
          );
        })}
        {props.mark !== undefined && <span className="learned" style={{ bottom: `${place(props.mark)}%` }} />}
        {second && <Line values={others} place={place} className="second" />}
        {props.line && <Line values={values} place={place} />}
        {tip && (
          <div className="chart-tip" style={at! < middle ? { left: `${((at! + 1) / bars.length) * 100}%` } : { right: `${(1 - at! / bars.length) * 100}%` }}>
            <strong>{whenText(tip.start, step)}</strong>
            {values[at!] === null ? <span>{msg.monitoring.noAnswers}</span> : line(name, text(values[at!]!), second && "key")}
            {second && others[at!] != null && line(second[0], text(others[at!]!), "key second")}
            {anyFailed && line(msg.monitoring.failed, text(failed(tip)), "failed")}
            {tip.versions.length > 0 && <span>{msg.monitoring.version2(tip.versions.join(" and "))}</span>}
          </div>
        )}
      </div>
      {!small && (
        <div className="chart-times">
          {[0, middle, bars.length - 1].map((i) => <span key={i}>{whenText(bars[i]!.start, step)}</span>)}
        </div>
      )}
    </figure>
  );
}
