import { msg } from "../i18n";
import { useInfiniteQuery, useQuery } from "@tanstack/react-query";
import { useEffect, useId, useRef, useState } from "react";
import { type ApiNode, type TableColumn } from "../api";
import { useApi } from "../where";
import { allDifferent, missingText, othersText, rangeText, short, tableText } from "../table";
import { errorText } from "../ui";
import "./data-preview.css";

const PAGE = 50; // as many as the server sends
/** A longer text may be cut off in its cell. */
const LONG = 30;

/** Cut off like any other until it is pressed: a hover title is out of reach by touch and keyboard. */
export function FullText({ text }: { text: string }) {
  const [open, setOpen] = useState(false);
  if (text.length <= LONG) return <bdi>{text}</bdi>;
  return (
    <button type="button" className="full-text" aria-expanded={open} onClick={() => setOpen(!open)}>
      <bdi>{text}</bdi>
    </button>
  );
}

/** The first and last column whose middle is in view. */
export function columnsInView(columns: { left: number; width: number }[], from: number, width: number): [number, number] {
  const seen = columns.flatMap(({ left, width: own }, i) => (left + own / 2 >= from && left + own / 2 <= from + width ? [i] : []));
  return [seen[0] ?? 0, seen.at(-1) ?? 0];
}

/** Says which columns are on show, and moves on to the others. Nothing if the table fits. */
function ColumnNav({ scroller }: { scroller: HTMLDivElement }) {
  const [shown, setShown] = useState<{ first: number; last: number; count: number } | null>(null);
  const places = () => [...scroller.querySelectorAll<HTMLElement>("thead th")].map((th) => ({ left: th.offsetLeft, width: th.offsetWidth }));
  useEffect(() => {
    const look = () => {
      const columns = places();
      if (scroller.scrollWidth <= scroller.clientWidth + 1) return setShown(null);
      const [first, last] = columnsInView(columns, scroller.scrollLeft, scroller.clientWidth);
      setShown({ first, last, count: columns.length });
    };
    const resized = new ResizeObserver(look); // also called at the start
    resized.observe(scroller);
    if (scroller.firstElementChild) resized.observe(scroller.firstElementChild);
    scroller.addEventListener("scroll", look, { passive: true });
    return () => {
      resized.disconnect();
      scroller.removeEventListener("scroll", look);
    };
  }, [scroller]);
  if (!shown) return null;
  const { first, last, count } = shown;
  const go = (to: number) => scroller.scrollTo({ left: places()[to]?.left ?? 0 });
  return (
    <div className="column-nav">
      <button type="button" className="button" aria-label={msg.table.previousColumns} disabled={scroller.scrollLeft < 1}
        onClick={() => go(Math.max(0, first - 1))}>
        {msg.table.previous}
      </button>
      <small role="status">
        {first === last ? msg.table.column(first + 1) : msg.table.columns(first + 1, last + 1)} {msg.table.of(count)}
      </small>
      <button type="button" className="button" aria-label={msg.table.nextColumns}
        disabled={scroller.scrollLeft + scroller.clientWidth >= scroller.scrollWidth - 1} onClick={() => go(Math.min(count - 1, last + 1))}>
        {msg.table.next}
      </button>
    </div>
  );
}

/** On a Data Loader that reads a table: what is in it, before anything runs. */
export function ViewTable({ node }: { node: ApiNode }) {
  const [open, setOpen] = useState(false);
  return (
    <div className="view-images">
      <button type="button" className="button" onClick={() => setOpen(true)}>
        {msg.table.viewTable}
      </button>
      {open && <TableDialog node={node} onClose={() => setOpen(false)} />}
    </div>
  );
}

function TableDialog({ node, onClose }: { node: ApiNode; onClose: () => void }) {
  const api = useApi();
  const ref = useRef<HTMLDialogElement>(null);
  const titleId = useId();
  const file = String(node.params?.dataset_path ?? "");
  const { data, error } = useQuery({
    queryKey: ["table", node.id, file],
    queryFn: () => api.table(node.id),
    staleTime: 0,
    retry: false,
  });
  const pages = useInfiniteQuery({
    queryKey: ["table-rows", node.id, file],
    queryFn: ({ pageParam }) => api.tableRows(node.id, pageParam),
    initialPageParam: 0,
    getNextPageParam: (last, all) => (last.length === PAGE ? all.length * PAGE : undefined),
    enabled: !!data,
    staleTime: 0,
    gcTime: 0, // opened again, it starts from the first rows
    retry: false,
  });
  const [scroller, setScroller] = useState<HTMLDivElement | null>(null);
  useEffect(() => ref.current?.showModal(), []);

  const rows = pages.data?.pages.flat() ?? [];
  const columns = data?.columns ?? [];
  const hidden = data ? data.column_count - columns.length : 0;
  const problem = error ?? pages.error;
  return (
    <dialog ref={ref} className="dialog images-dialog table-dialog" aria-labelledby={titleId} onClose={onClose}>
      <header>
        <h2 id={titleId} dir="auto">
          {file.split(/[\\/]/).pop()}
        </h2>
        <button type="button" className="icon-button" aria-label={msg.table.close} title={msg.table.close} onClick={() => ref.current?.close()}>
          ×
        </button>
      </header>
      {problem && (
        <p className="error" role="alert">
          {errorText(problem)}
        </p>
      )}
      {!data && !error && (
        <p className="hint" role="status">
          {msg.table.openingTheTable}
        </p>
      )}
      {data && (
        <>
          <p>
            {tableText(data)}
            {hidden > 0 && msg.table.shownAreTheFirst(columns.length - 1)}
          </p>
          {scroller && <ColumnNav scroller={scroller} />}
          <div ref={setScroller} className="table-scroll" tabIndex={0} role="region" aria-label={msg.table.theTable}>
            <table>
              <thead>
                <tr>
                  {columns.map((c, i) => (
                    <th key={i} className={c.kind} scope="col" title={c.name}>
                      <FullText text={c.name} />
                      {data.has_target && i === columns.length - 1 && <small>{msg.table.targetY}</small>}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {data.rows > 0 && (
                  <tr className="about">
                    {columns.map((c, i) => (
                      <td key={i}>
                        <About column={c} rows={data.rows} />
                      </td>
                    ))}
                  </tr>
                )}
                {rows.map((row, i) => (
                  <tr key={i}>
                    {row.map((cell, j) => (
                      <td key={j} className={columns[j]?.kind} title={cell ?? undefined}>
                        {cell === null ? <em>{msg.table.missing}</em> : <FullText text={cell} />}
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <div className="section-title">
            <small role="status">
              {pages.isFetching ? msg.table.openingTheRows : msg.table.ofRows(rows.length.toLocaleString("en"), data.rows.toLocaleString("en"))}
            </small>
            {pages.hasNextPage && rows.length < data.rows && (
              <button type="button" className="button" disabled={pages.isFetching} onClick={() => void pages.fetchNextPage()}>
                {msg.table.showMoreRows}
              </button>
            )}
          </div>
        </>
      )}
    </dialog>
  );
}

/** How the values of a column are spread. */
function About({ column, rows }: { column: TableColumn; rows: number }) {
  const { bars, values, min, max, mean } = column;
  const most = Math.max(1, ...(bars ?? []), ...(values ?? []).map((v) => v.count));
  const others = othersText(column, rows);
  return (
    <>
      {bars && (
        <details className="distribution">
          <summary aria-label={msg.table.distributionOf(column.name)}>
            <div className="spread" aria-hidden="true">
              {bars.map((count, i) => (
                <i key={i} title={rangeText(column, i)} style={{ height: count ? `max(2px, ${(count / most) * 100}%)` : 0 }} />
              ))}
            </div>
            <small>{msg.table.ranges}</small>
          </summary>
          <ul>
            {bars.map((_, i) => (
              <li key={i}>{rangeText(column, i)}</li>
            ))}
          </ul>
        </details>
      )}
      {values && !allDifferent(column) && (
        <ul className="often">
          {values.map((v) => (
            <li key={v.value} title={v.value}>
              <i style={{ width: `${(v.count / most) * 100}%` }} />
              <span>
                <FullText text={v.value} />
              </span>
              <span>{v.count.toLocaleString("en")}</span>
            </li>
          ))}
        </ul>
      )}
      {!values && min !== undefined && max !== undefined && (
        <small>
          {msg.table.to(short(min), short(max))}
        </small>
      )}
      {!values && mean != null && <small>{msg.table.average(short(mean))}</small>}
      {values && others && <small>{others}</small>}
      {column.missing > 0 && <small className="missing">{missingText(column.missing, rows)}</small>}
    </>
  );
}
