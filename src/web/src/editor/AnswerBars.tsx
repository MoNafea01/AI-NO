import { msg } from "../i18n";
import { useState } from "react";
import type { ByAnswer } from "../api";
import { insteadText, namesIn } from "../golden";

const SHOWN = 10;
/** A larger table cannot be read. */
const MOST_IN_TABLE = 15;

/** How many are right for each answer, and what is taken for what. With `onChoose` each can be chosen. */
export function AnswerBars(props: {
  groups: ByAnswer[];
  isChosen?: (wanted: string, said?: string) => boolean;
  onChoose?: (wanted: string, said?: string) => void;
}) {
  const { groups, isChosen, onChoose } = props;
  const [more, setMore] = useState(false);
  const names = namesIn(groups);
  const rows = [...groups].sort((a, b) => names.indexOf(a.answer) - names.indexOf(b.answer));
  return (
    <>
      <p className="legend">
        <span>
          <i /> {msg.answerBars.right}
        </span>
        <span>
          <i className="failed" /> {msg.answerBars.wrong}
        </span>
      </p>
      <ul className="by-answer">
        {(more ? groups : groups.slice(0, SHOWN)).map((g) => {
          const inside = (
            <>
              <strong dir="auto">{g.answer}</strong>
              <div className="parts" aria-hidden="true">
                {g.right > 0 && <i style={{ flex: g.right }} />}
                {g.right < g.total && <i className="failed" style={{ flex: g.total - g.right }} />}
              </div>
              <span>
                {msg.answerBars.of(g.right.toLocaleString("en"), g.total.toLocaleString("en"))}
              </span>
              {g.instead.length > 0 && <small dir="auto">{insteadText(g)}</small>}
            </>
          );
          return (
            <li key={g.answer}>
              {onChoose ? (
                <button aria-pressed={isChosen?.(g.answer)} onClick={() => onChoose(g.answer)}>
                  {inside}
                </button>
              ) : (
                <div>{inside}</div>
              )}
            </li>
          );
        })}
      </ul>
      {!more && groups.length > SHOWN && (
        <button type="button" className="button" onClick={() => setMore(true)}>
          {msg.answerBars.showAll(groups.length)}
        </button>
      )}
      {groups.some((g) => g.instead.length) && names.length <= MOST_IN_TABLE && (
        <details className="mixed">
          <summary>{msg.answerBars.showWhatItTakes}</summary>
          <p className="hint">{msg.answerBars.eachRowIsA}</p>
          <div className="numbers" tabIndex={0} role="region" aria-label={msg.answerBars.whatItTakesFor}>
            <table>
              <thead>
                <tr>
                  <th scope="col">{msg.answerBars.rightAnswer}</th>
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
                      if (!count) return <td key={said} />;
                      return (
                        <td key={said}>
                          {onChoose ? (
                            <button
                              className={right ? "right" : undefined}
                              aria-pressed={isChosen?.(g.answer, said)}
                              aria-label={msg.answerBars.answered(g.answer, said, count)}
                              onClick={() => onChoose(g.answer, said)}
                            >
                              {count}
                            </button>
                          ) : (
                            <b className={right ? undefined : "wrong"}>{count.toLocaleString("en")}</b>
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
    </>
  );
}
