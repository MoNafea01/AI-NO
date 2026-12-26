import { useInfiniteQuery, useQuery } from "@tanstack/react-query";
import { useEffect, useId, useRef, useState } from "react";
import { type ApiNode, type TableColumn } from "../api";
import { useApi } from "../where";
import { allDifferent, missingText, othersText, rangeText, short, tableText } from "../table";
import { errorText } from "../ui";

const PAGE = 50; // as many as the server sends

/** On a Data Loader that reads a table: what is in it, before anything runs. */
export function ViewTable({ node }: { node: ApiNode }) {
  const [open, setOpen] = useState(false);
  return (
    <div className="view-images">
      <button type="button" className="button" onClick={() => setOpen(true)}>
        View table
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
        <button type="button" className="icon-button" aria-label="Close" title="Close" onClick={() => ref.current?.close()}>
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
          Opening the table…
        </p>
      )}
      {data && (
        <>
          <p>
            {tableText(data)}
            {hidden > 0 && ` Shown are the first ${columns.length - 1} columns and the last one.`}
          </p>
          <div className="table-scroll" tabIndex={0} role="region" aria-label="The table">
            <table>
              <thead>
                <tr>
                  {columns.map((c, i) => (
                    <th key={i} className={c.kind} scope="col" title={c.name}>
                      <bdi>{c.name}</bdi>
                      {data.has_target && i === columns.length - 1 && <small>Target (y)</small>}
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
                        {cell === null ? <em>missing</em> : <bdi>{cell}</bdi>}
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <div className="section-title">
            <small role="status">
              {pages.isFetching ? "Opening the rows…" : `${rows.length.toLocaleString("en")} of ${data.rows.toLocaleString("en")} rows`}
            </small>
            {pages.hasNextPage && rows.length < data.rows && (
              <button type="button" className="button" disabled={pages.isFetching} onClick={() => void pages.fetchNextPage()}>
                Show more rows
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
        <div className="spread" aria-hidden="true">
          {bars.map((count, i) => (
            <i key={i} title={rangeText(column, i)} style={{ height: count ? `max(2px, ${(count / most) * 100}%)` : 0 }} />
          ))}
        </div>
      )}
      {values && !allDifferent(column) && (
        <ul className="often">
          {values.map((v) => (
            <li key={v.value} title={v.value}>
              <i style={{ width: `${(v.count / most) * 100}%` }} />
              <span>
                <bdi>{v.value}</bdi>
              </span>
              <span>{v.count.toLocaleString("en")}</span>
            </li>
          ))}
        </ul>
      )}
      {!values && min !== undefined && max !== undefined && (
        <small>
          {short(min)} to {short(max)}
        </small>
      )}
      {!values && mean != null && <small>Average {short(mean)}</small>}
      {values && others && <small>{others}</small>}
      {column.missing > 0 && <small className="missing">{missingText(column.missing, rows)}</small>}
    </>
  );
}
