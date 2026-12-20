import { type ReactNode, useState } from "react";

const closed = new Set<string>(); // kept while the page is open, so the next node looks the same

/** A part of the inspector that opens and closes. `note` sums it up while it is closed. */
export function Section({ title, note, children }: { title: string; note?: string; children: ReactNode }) {
  const [open, setOpen] = useState(!closed.has(title));
  return (
    <details
      className="section"
      open={open}
      onToggle={(e) => {
        const now = e.currentTarget.open;
        setOpen(now);
        if (now) closed.delete(title);
        else closed.add(title);
      }}
    >
      <summary>
        <h3>{title}</h3>
        {!open && note && <small>{note}</small>}
      </summary>
      <div className="section-body">{children}</div>
    </details>
  );
}
