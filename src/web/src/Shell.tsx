import { useQuery, useQueryClient } from "@tanstack/react-query";
import { type ReactNode, useEffect, useRef, useState, useSyncExternalStore } from "react";
import { Link, NavLink, useNavigate } from "react-router";
import { AccountMenu } from "./Account";
import { api } from "./api";
import { useAccount } from "./App";
import { AppearanceMenu } from "./AppearanceMenu";
import { Icon, type IconName } from "./icons";
import { showIntro } from "./intro";
import { RunsBell } from "./Notifications";
import { ChooseExample } from "./Projects";
import { SettingsDialog } from "./Settings";
import { Mark } from "./ui";
import "./shell.css";

const TEXT = {
  places: "Places",
  learn: "Learn",
  local: "Local",
  server: "Server",
  home: "Home",
  projects: "Projects",
  subflows: "Subflows",
  inference: "Inference",
  examples: "Examples",
  guide: "Guide",
  shortcuts: "Shortcuts",
  settings: "Settings",
  more: "More",
  close: "Close",
  collapse: "Collapse the sidebar",
  expand: "Expand the sidebar",
};
const SHORTCUTS: [keys: string, does: string][] = [
  ["Ctrl+Enter", "Run the workflow"],
  ["Ctrl+Z", "Undo"],
  ["Ctrl+Shift+Z", "Redo"],
  ["Delete or Backspace", "Remove what is selected on the canvas"],
  ["Escape", "Close a menu or a dialog"],
];
const RAIL_KEY = "aino.rail";

/** Whether a media query holds, kept up to date. */
export function useMedia(query: string) {
  return useSyncExternalStore(
    (changed) => {
      const media = window.matchMedia?.(query);
      media?.addEventListener("change", changed);
      return () => media?.removeEventListener("change", changed);
    },
    () => window.matchMedia?.(query).matches ?? false,
  );
}

/** Icons only on a tablet, unless chosen otherwise in this browser. */
export function railCollapsed(saved: string | null, narrow: boolean) {
  return saved === "open" ? false : saved === "collapsed" ? true : narrow;
}

function useRail() {
  const narrow = useMedia("(max-width: 1023px)");
  const [saved, setSaved] = useState(() => {
    try {
      return localStorage.getItem(RAIL_KEY);
    } catch {
      return null; // storage is blocked
    }
  });
  const collapsed = railCollapsed(saved, narrow);
  const toggle = () => {
    const next = collapsed ? "open" : "collapsed";
    setSaved(next);
    try {
      localStorage.setItem(RAIL_KEY, next);
    } catch {
      // It lasts as long as the page.
    }
  };
  return [collapsed, toggle] as const;
}

/** The pages beside the editor: a rail of places, a bar for the page's actions, and tabs on a phone. */
export function Shell({ actions, children }: { actions?: ReactNode; children: ReactNode }) {
  const { isLocal, canServe } = useAccount();
  const phone = useMedia("(max-width: 639px)");
  const [collapsed, toggle] = useRail();
  const [open, setOpen] = useState<"examples" | "shortcuts" | "settings" | "more" | null>(null);
  const queryClient = useQueryClient();
  const navigate = useNavigate();
  const close = () => setOpen(null);
  const projects = useQuery({ queryKey: ["projects"], queryFn: api.projects });
  const subflows = useQuery({ queryKey: ["subflows"], queryFn: api.subflows });
  const flows = useQuery({ queryKey: ["inference", "here"], queryFn: api.inferenceFlows, enabled: canServe });
  const places: { to: string; icon: IconName; label: string; count?: number }[] = [
    { to: "/", icon: "home", label: TEXT.home },
    { to: "/projects", icon: "projects", label: TEXT.projects, count: projects.data?.length },
    { to: "/subflows", icon: "subflows", label: TEXT.subflows, count: subflows.data?.length },
    ...(canServe ? [{ to: "/inference", icon: "inference" as const, label: TEXT.inference, count: flows.data?.length }] : []),
  ];
  const item = (icon: IconName, label: string, onClick: () => void) => (
    <button className="rail-item" title={label} onClick={onClick}>
      <Icon name={icon} />
      <span className="rail-label">{label}</span>
    </button>
  );
  const learn = (
    <>
      {item("sparkle", TEXT.examples, () => setOpen("examples"))}
      <NavLink to="/guide" className="rail-item" title={TEXT.guide} onClick={showIntro}>
        <Icon name="book" />
        <span className="rail-label">{TEXT.guide}</span>
      </NavLink>
      {item("keyboard", TEXT.shortcuts, () => setOpen("shortcuts"))}
    </>
  );
  const brand = (
    <Link to="/" className="brand" aria-label={`AI-NO, ${TEXT.home}`}>
      <Mark /> <span className="rail-label">AI-NO</span>
    </Link>
  );

  return (
    <div className={`projects shell${collapsed ? " collapsed" : ""}`}>
      {!phone && (
        <aside className="rail">
          <div className="rail-brand">
            {brand}
            <span className="rail-badge rail-label">{isLocal ? TEXT.local : TEXT.server}</span>
          </div>
          <nav aria-label={TEXT.places}>
            {places.map((p) => (
              <NavLink key={p.to} to={p.to} end={p.to === "/"} className="rail-item" title={p.label}>
                <Icon name={p.icon} />
                <span className="rail-label">{p.label}</span>
                {p.count !== undefined && <span className="rail-count rail-label">{p.count}</span>}
              </NavLink>
            ))}
          </nav>
          <p className="rail-head rail-label">{TEXT.learn}</p>
          {learn}
          <div className="rail-end">
            <AppearanceMenu labelled />
            {item("settings", TEXT.settings, () => setOpen("settings"))}
            {item("sidebar", collapsed ? TEXT.expand : TEXT.collapse, toggle)}
            <AccountMenu />
          </div>
        </aside>
      )}
      <div className="shell-main">
        <header>
          {phone && brand}
          <div className="page-actions">{actions}</div>
          <div className="header-end">
            {phone ? <AppearanceMenu /> : (
              <Link to="/guide" className="icon-button" aria-label={TEXT.guide} title={TEXT.guide} onClick={showIntro}>
                <Icon name="help" />
              </Link>
            )}
            <RunsBell />
            {phone && <AccountMenu />}
          </div>
        </header>
        {children}
      </div>
      {phone && (
        <nav className="tab-bar" aria-label={TEXT.places}>
          {places.map((p) => (
            <NavLink key={p.to} to={p.to} end={p.to === "/"}>
              <Icon name={p.icon} />
              {p.label}
            </NavLink>
          ))}
          <button onClick={() => setOpen("more")}>
            <Icon name="more" />
            {TEXT.more}
          </button>
        </nav>
      )}
      {open === "more" && (
        <Sheet title={TEXT.more} onClose={close}>
          <div className="more-list">
            {learn}
            {item("settings", TEXT.settings, () => setOpen("settings"))}
          </div>
        </Sheet>
      )}
      {open === "shortcuts" && (
        <Sheet title={TEXT.shortcuts} onClose={close}>
          <dl className="shortcuts">
            {SHORTCUTS.map(([keys, does]) => (
              <div key={keys}>
                <dt>{does}</dt>
                <dd><kbd dir="ltr">{keys}</kbd></dd>
              </div>
            ))}
          </dl>
        </Sheet>
      )}
      {open === "settings" && <SettingsDialog onClose={close} />}
      {open === "examples" && (
        <ChooseExample
          onClose={close}
          onMade={(id) => {
            void queryClient.invalidateQueries({ queryKey: ["projects"] });
            navigate(`/projects/${id}`);
          }}
        />
      )}
    </div>
  );
}

function Sheet({ title, onClose, children }: { title: string; onClose: () => void; children: ReactNode }) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => ref.current?.showModal(), []);
  return (
    <dialog ref={ref} className="dialog sheet" aria-label={title} onClose={onClose}>
      <div className="sheet-head">
        <h2>{title}</h2>
        <button className="icon-button" aria-label={TEXT.close} title={TEXT.close} onClick={() => ref.current?.close()}>
          <Icon name="close" />
        </button>
      </div>
      {children}
    </dialog>
  );
}
