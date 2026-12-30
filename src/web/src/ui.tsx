import { locale, msg } from "./i18n";
import "./editor/accessible-tabs.css";
import "./editor/typography.css";
import { createContext, type FormEvent, type ReactNode, use, useCallback, useEffect, useId, useRef, useState } from "react";
import { useAppearance } from "./appearance";
import { Icon, type IconName } from "./icons";

// ── Toasts ──────────────────────────────────────────────────────────

interface Toast {
  id: number;
  text: string;
  tone: "info" | "bad";
  action?: { label: string; run: () => void };
}
type Notify = (text: string, options?: { tone?: Toast["tone"]; action?: Toast["action"] }) => void;

const ToastContext = createContext<Notify>(() => {});
export const useToast = () => use(ToastContext);
export const errorText = (error: unknown) =>
  error instanceof Error ? error.message : msg.ui.somethingWentWrong;

let nextToast = 0;

export function Toasts({ children }: { children: ReactNode }) {
  const [toasts, setToasts] = useState<Toast[]>([]);
  const close = useCallback((id: number) => setToasts((all) => all.filter((t) => t.id !== id)), []);
  const notify = useCallback<Notify>(
    (text, { tone = "info", action } = {}) => {
      const id = ++nextToast;
      setToasts((all) => [...all.filter((t) => t.text !== text).slice(-2), { id, text, tone, action }]);
      setTimeout(() => close(id), action || tone === "bad" ? 9000 : 4000);
    },
    [close],
  );
  return (
    <ToastContext value={notify}>
      {children}
      <div className="toasts" role="status">
        {toasts.map((t) => (
          <div key={t.id} className={`toast ${t.tone}`}>
            <span dir="auto">{t.text}</span>
            {t.action && (
              <button
                onClick={() => {
                  t.action!.run();
                  close(t.id);
                }}
              >
                {t.action.label}
              </button>
            )}
            <button aria-label={msg.ui.dismiss} onClick={() => close(t.id)}>
              ×
            </button>
          </div>
        ))}
      </div>
    </ToastContext>
  );
}

// ── Dialogs ─────────────────────────────────────────────────────────

/** A modal form. `onSubmit` may throw: the message is shown and the dialog stays open. */
export function FormDialog(props: {
  title: string;
  submit: string;
  danger?: boolean;
  /** Something must be put right first, so there is nothing to submit. */
  blocked?: boolean;
  onClose: () => void;
  onSubmit: (values: Record<string, string>) => Promise<unknown>;
  children: ReactNode;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  const titleId = useId();
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [slow, setSlow] = useState(false);
  useEffect(() => ref.current?.showModal(), []);
  useEffect(() => {
    if (!busy) return setSlow(false);
    const timer = setTimeout(() => setSlow(true), 1000);
    return () => clearTimeout(timer);
  }, [busy]);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const values = Object.fromEntries(new FormData(event.currentTarget)) as Record<string, string>;
    if (busy) return;
    setBusy(true);
    try {
      await props.onSubmit(values);
      props.onClose();
    } catch (e) {
      setError(errorText(e));
      setBusy(false);
    }
  }

  return (
    <dialog ref={ref} className="dialog" aria-labelledby={titleId} onClose={props.onClose} onCancel={(e) => { if (busy) e.preventDefault(); }}>
      <form onSubmit={submit} onChange={() => setError("")}>
        <h2 id={titleId}>{props.title}</h2>
        {props.children}
        {error && (
          <p className="error" role="alert">
            {error}
          </p>
        )}
        {slow && (
          <p className="hint" role="status">
            {msg.ui.workingOnIt}
          </p>
        )}
        <div className="dialog-actions">
          <button type="button" className="button quiet" disabled={busy} onClick={props.onClose}>
            {msg.ui.cancel}
          </button>
          <button className={`button ${props.danger ? "danger" : "primary"}`} disabled={busy || props.blocked}>
            {props.submit}
          </button>
        </div>
      </form>
    </dialog>
  );
}

export function saveBlob(blob: Blob, name: string) {
  const url = URL.createObjectURL(blob);
  Object.assign(document.createElement("a"), { href: url, download: name }).click();
  setTimeout(() => URL.revokeObjectURL(url), 10_000);
}

// ── Menu ────────────────────────────────────────────────────────────

export interface MenuItem {
  label: string;
  icon?: IconName;
  run: () => void;
  danger?: boolean;
  disabled?: boolean;
}

export function Menu({ label, text, head, items }: { label: string; text?: ReactNode; head?: ReactNode; items: MenuItem[] }) {
  const [open, setOpen] = useState(false);
  const root = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    root.current?.querySelector<HTMLElement>("[role=menuitem]:not(:disabled)")?.focus();
    const outside = (e: PointerEvent) => {
      if (!root.current?.contains(e.target as Node)) setOpen(false);
    };
    document.addEventListener("pointerdown", outside);
    return () => document.removeEventListener("pointerdown", outside);
  }, [open]);

  function onKeyDown(event: React.KeyboardEvent) {
    if (!open) return;
    const all = [...root.current!.querySelectorAll<HTMLElement>("[role=menuitem]:not(:disabled)")];
    const step = { ArrowDown: 1, ArrowUp: -1 }[event.key];
    if (step) {
      event.preventDefault();
      const i = all.indexOf(document.activeElement as HTMLElement);
      all[(i + step + all.length) % all.length]?.focus();
    } else if (event.key === "Escape") {
      event.stopPropagation();
      setOpen(false);
      root.current!.querySelector<HTMLElement>("button")?.focus();
    }
  }

  return (
    <div className="menu" ref={root} onKeyDown={onKeyDown} onBlur={(e) => {
      if (!e.currentTarget.contains(e.relatedTarget as Node | null)) setOpen(false);
    }}>
      <button
        className={text ? "button quiet" : "icon-button"}
        aria-label={label}
        aria-haspopup="menu"
        aria-expanded={open}
        onClick={() => setOpen(!open)}
      >
        {text ?? <Icon name="more" />}
      </button>
      {open && (
        <div role="menu" className="menu-items">
          {head && <div className="menu-head">{head}</div>}
          {items.map((item) => (
            <button
              key={item.label}
              role="menuitem"
              className={item.danger ? "danger-text" : undefined}
              disabled={item.disabled}
              onClick={() => {
                setOpen(false);
                root.current?.querySelector<HTMLElement>("button")?.focus();
                item.run();
              }}
            >
              {item.icon && <Icon name={item.icon} />}
              {item.label}
            </button>
          ))}
        </div>
      )}
    </div>
  );
}



export function timeAgo(iso: string | null): string {
  if (!iso) return "";
  const minutes = Math.round((Date.now() - new Date(iso).getTime()) / 60_000);
  if (minutes < 1) return msg.ui.justNow;
  const relative = new Intl.RelativeTimeFormat(locale(), { numeric: "auto" });
  if (minutes < 60) return relative.format(-minutes, "minute");
  if (minutes < 60 * 24) return relative.format(-Math.round(minutes / 60), "hour");
  return relative.format(-Math.round(minutes / 60 / 24), "day");
}

const MARKS = {
  bench: "M6 15C16 15 15 5 26 5",
  circuit: "M6 15H16V5H26",
  metro: "M6 15H11L21 5H26",
  atelier: "M6 15C16 15 15 5 26 5",
};

export function Mark() {
  const { theme } = useAppearance();
  return (
    <svg className="mark" viewBox="0 0 32 20" aria-hidden="true">
      <path d={MARKS[theme]} />
      <circle cx="6" cy="15" r="3.6" />
      <circle cx="26" cy="5" r="3.6" />
    </svg>
  );
}

export const sizeText = (bytes: number) =>
  bytes < 1024 * 1024
    ? msg.ui.kb(Math.max(1, Math.round(bytes / 1024)))
    : msg.ui.mb((bytes / 1024 / 1024).toFixed(1));

/** The next tab in a horizontal tab list. */
export function nextTab(key: string, index: number, count: number, rtl = false): number | null {
  if (key === "Home") return 0;
  if (key === "End") return count - 1;
  const step = key === "ArrowRight" ? 1 : key === "ArrowLeft" ? -1 : 0;
  return step ? (index + (rtl ? -step : step) + count) % count : null;
}

export function Tabs<T extends string>({ label, items, value, onChange, icons, children }: {
  label: string; items: readonly T[]; value: T; onChange: (value: T) => void; icons?: Partial<Record<T, IconName>>; children: ReactNode;
}) {
  const id = useId();
  return <>
    <div className="tabs" role="tablist" aria-label={label} onKeyDown={(event) => {
      const index = items.indexOf(value);
      const next = nextTab(event.key, index, items.length, getComputedStyle(event.currentTarget).direction === "rtl");
      if (next === null) return;
      event.preventDefault();
      onChange(items[next]!);
      event.currentTarget.querySelectorAll<HTMLButtonElement>('[role="tab"]')[next]?.focus();
    }}>
      {items.map((item, index) => <button key={item} id={`${id}-tab-${index}`} role="tab"
        aria-selected={item === value} aria-controls={`${id}-panel-${index}`}
        tabIndex={item === value ? 0 : -1} onClick={() => onChange(item)}>{icons?.[item] && <Icon name={icons[item]} />}{item}</button>)}
    </div>
    {items.map((item, index) => <div key={item} className="tab-panel" role="tabpanel" id={`${id}-panel-${index}`}
      aria-labelledby={`${id}-tab-${index}`} hidden={item !== value} tabIndex={0}>{item === value && children}</div>)}
  </>;
}
