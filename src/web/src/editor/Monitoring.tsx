import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { type ReactNode, useState } from "react";
import { api, type Bar, type Counts, type Monitoring } from "../api";
import { formatValue } from "../graph";
import { answersOf, changesOf, countText, PERIODS, shareIn, shareText, timeText, whenText } from "../monitoring";
import { errorText } from "../ui";

const ERRORS: Record<string, string> = {
  wrong: "The request was wrong, such as a missing column or a file that is not an image",
  key: "The key was wrong",
  stopped: "The endpoint was stopped",
  unavailable: "The model was still loading, or did not answer",
  other: "Something else went wrong",
};

const percent = (value: number | null) => (value === null ? "–" : `${Math.round(value * 100)}%`);

/** How an endpoint does: how much it is asked, how fast it is, and what it answers. */
export function MonitoringPage({ id }: { id: string }) {
  const [hours, setHours] = useState(24);
  const { data, error } = useQuery({
    queryKey: ["monitoring", id, hours],
    queryFn: () => api.monitoring(id, hours),
    staleTime: 0,
    refetchInterval: 10_000,
    placeholderData: keepPreviousData,
  });
  return (
    <main className="endpoint monitoring">
      <div>
        <section>
          <div className="section-title">
            <h2>Monitoring</h2>
            <div className="periods" role="group" aria-label="Period">
              {PERIODS.map((p) => (
                <button key={p.hours} className="button quiet" aria-pressed={p.hours === hours} onClick={() => setHours(p.hours)}>
                  {p.name}
                </button>
              ))}
            </div>
          </div>
          {error && (
            <p className="error" role="alert">
              {errorText(error)}
            </p>
          )}
          {data && !data.total.requests && <p>No program asked this flow in this time.</p>}
          {data && data.total.requests > 0 && <Tiles total={data.total} />}
          <p className="hint">
            Requests of programs, not what you try here. AI-NO keeps only these numbers, for 90 days, and never what was sent.
          </p>
        </section>
        {data && data.total.requests > 0 && <Charts data={data} />}
      </div>
    </main>
  );
}

function Tiles({ total }: { total: Counts }) {
  const tiles: [string, string, string][] = [
    ["Requests", countText(total.requests), total.rows === 1 ? "1 answer" : `${countText(total.rows)} answers`],
    ["Failed", countText(total.failed), `${shareText(total.failed, total.requests)} of the requests`],
    ["Usual time", timeText(total.usual_ms), "Half are faster"],
    ["Slowest 5%", timeText(total.slow_ms), "They take this long or more"],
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
  const { bars, step, total, versions } = data;
  const answers = answersOf(total);
  const rows = answers.reduce((sum, a) => sum + a.rows, 0);
  const errors = Object.entries(total.errors).sort((a, b) => b[1] - a[1]);
  return (
    <>
      <section>
        <h2>Requests</h2>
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
          <h2>Usual time to answer</h2>
          <Chart bars={bars} step={step} value={(b) => b.usual_ms} text={timeText} name="Usual time" />
        </section>
      )}
      {answers.length > 0 && (
        <section>
          <h2>Answers</h2>
          <p className="hint">The part that each answer has, over time. If it changes much, what programs send may have changed.</p>
          <ul className="answer-shares">
            {answers.map((a) => (
              <li key={a.label}>
                <div>
                  <strong dir="auto">{a.label}</strong>
                  <span>{shareText(a.rows, rows)}</span>
                </div>
                <Chart small bars={bars} step={step} value={(b) => shareIn(b, a.names)} text={percent} name={a.label} most={1} />
              </li>
            ))}
          </ul>
        </section>
      )}
      {total.mean !== null && (
        <section>
          <h2>Answers</h2>
          <p>
            {formatValue(total.mean)} on average, from {formatValue(total.least)} to {formatValue(total.most)}
          </p>
          <Chart bars={bars} step={step} value={(b) => b.mean} text={formatValue} name="Average answer" />
        </section>
      )}
      {total.sure !== null && (
        <section>
          <h2>How sure the model is</h2>
          <p className="hint">The probability of the answer it gave, on average: {percent(total.sure)}.</p>
          <Chart bars={bars} step={step} value={(b) => b.sure} text={percent} name="How sure" most={1} />
        </section>
      )}
      {versions.length > 0 && (
        <section>
          <h2>Versions</h2>
          <Table
            head={["Version", "Answered", "Usual time", "Slowest 5%", ...(total.sure === null ? [] : ["How sure"])]}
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
      <section>
        <details>
          <summary>Show the numbers as a table</summary>
          <Table
            head={["From", "Requests", "Failed", "Usual time", ...(total.sure === null ? [] : ["How sure"]), ...answers.map((a) => a.label)]}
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
    </>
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

/** One bar for each part of the time. Null is no bar, as there was nothing to measure. */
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
}) {
  const { bars, step, value, failed, text, name, small } = props;
  const [at, setAt] = useState<number | null>(null);
  const values = bars.map(value);
  const known = values.filter((v) => v !== null);
  // Averages can be below zero, and then the bars hang from it.
  const top = props.most ?? Math.max(0, ...known);
  const bottom = Math.min(0, ...known);
  const range = top - bottom || 1;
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
    <figure className={small ? "chart small" : "chart"} role="img" aria-label={`${name} over time. The numbers are in the table below.`}>
      {anyFailed && (
        <figcaption>
          <span><i /> Answered</span>
          <span><i className="failed" /> Failed</span>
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
              {v !== null && v !== 0 && (
                <div className={v < 0 ? "bar below" : "bar"} style={{ height: height(v), bottom: `${((v < 0 ? v - bottom : -bottom) / range) * 100}%` }}>
                  {bad > 0 && <div className="failed" style={{ height: `${(bad / v) * 100}%` }} />}
                  {bad < v || v < 0 ? <div /> : null}
                </div>
              )}
            </div>
          );
        })}
        {tip && (
          <div className="chart-tip" style={at! < middle ? { left: `${((at! + 1) / bars.length) * 100}%` } : { right: `${(1 - at! / bars.length) * 100}%` }}>
            <strong>{whenText(tip.start, step)}</strong>
            {values[at!] === null ? <span>No answers</span> : line(name, text(values[at!]!))}
            {anyFailed && line("Failed", text(failed(tip)), "failed")}
            {tip.versions.length > 0 && <span>Version {tip.versions.join(" and ")}</span>}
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
