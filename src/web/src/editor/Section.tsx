import { type ReactNode, useState } from "react";

const chosen = new Map<string, boolean>(); // kept while the page is open, so the next node looks the same

/**
 * A part of the inspector that opens and closes. `note` sums it up while it is closed.
 * It starts open, or closed if `closedAtFirst`, until it is opened or closed by hand.
 */
export function Section(props: { title: string; note?: string; closedAtFirst?: boolean; children: ReactNode }) {
  const { title, note, children } = props;
  const [open, setOpen] = useState(chosen.get(title) ?? !props.closedAtFirst);
  return (
    <details
      className="section"
      open={open}
      onToggle={(e) => {
        const now = e.currentTarget.open;
        setOpen(now);
        chosen.set(title, now);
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
