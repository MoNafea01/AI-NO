import { LANGUAGES, msg } from "./i18n";
import { type CSSProperties, useEffect, useId, useMemo, useRef, useState } from "react";
import {
  type Appearance, isDark, MODES, setAppearance, setColour, setColours, THEMES, tokensOf, useAppearance, useUnsent,
} from "./appearance";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api, type Compute as Found, type Device, type RunPlace } from "./api";
import { useAccount } from "./App";
import { QuitButton, TorchSetting, useInstallation } from "./Installation";
import { OnlineOnly, ProfileSetting, SecuritySetting, useMe } from "./Profile";
import { SyncSetting, useSync } from "./Sync";
import { errorText } from "./ui";
import { AboutSetting } from "./Updates";
import { hardToSee, PART_GROUPS, PARTS } from "./colours";

const SECTIONS = [
  { id: "profile", get label() { return msg.settings.profile; }, Content: ProfileSetting },
  { id: "security", get label() { return msg.settings.security; }, Content: SecuritySetting },
  { id: "sync", get label() { return msg.settings.sync; }, Content: SyncSetting },
  { id: "personalization", get label() { return msg.settings.appearance; }, Content: Personalization },
  { id: "compute", get label() { return msg.settings.compute; }, Content: Compute },
  { id: "about", get label() { return msg.settings.about; }, Content: AboutSetting },
] as const;
type SectionId = (typeof SECTIONS)[number]["id"];
/** They are about an account. */
const SIGNED_IN: SectionId[] = ["profile", "security", "sync"];
const ONLINE: SectionId[] = ["profile", "security"];

export function SettingsDialog({ first = "personalization", onClose }: { first?: SectionId; onClose: () => void }) {
  const ref = useRef<HTMLDialogElement>(null);
  const [section, setSection] = useState<SectionId>(first);
  const signedIn = !!useMe()?.email;
  const { isLocal } = useAccount();
  const { label, Content } = SECTIONS.find((s) => s.id === section)!;
  useEffect(() => ref.current?.showModal(), []);

  return (
    <dialog ref={ref} className="dialog settings" aria-label={msg.settings.settings} onClose={onClose}>
      <nav aria-label={msg.settings.settings}>
        <h2>{msg.settings.settings}</h2>
        {SECTIONS.filter((s) => (signedIn || !SIGNED_IN.includes(s.id)) && (isLocal || s.id !== "sync")).map((s) => (
          <button key={s.id} aria-current={s.id === section || undefined} onClick={() => setSection(s.id)}>
            {s.label}
          </button>
        ))}
        <QuitButton />
      </nav>
      <section key={section} aria-label={label}>
        <header>
          <h3>{label}</h3>
          <button className="icon-button" aria-label={msg.settings.closeSettings} title={msg.settings.closeSettings} onClick={() => ref.current?.close()}>
            ×
          </button>
        </header>
        {ONLINE.includes(section) ? <OnlineOnly><Content /></OnlineOnly> : <Content />}
      </section>
    </dialog>
  );
}

function Personalization() {
  const look = useAppearance();
  const { theme, mode } = look;
  const unsent = useUnsent();
  return (
    <>
      <fieldset>
        <legend>{msg.settings.theme}</legend>
        <div className="theme-choices">
          {THEMES.map((t) => (
            <label key={t.id} className="theme-choice">
              <input
                type="radio"
                name="theme"
                checked={theme === t.id}
                onChange={() => setAppearance({ theme: t.id })}
              />
              <Sample theme={t.id} style={tokensOf(look, t.id)} />
              <strong>{t.label}</strong>
              <small>{t.note}</small>
            </label>
          ))}
        </div>
      </fieldset>
      <fieldset>
        <legend>{msg.settings.lightOrDark}</legend>
        <div className="segments">
          {MODES.map((m) => (
            <label key={m.id}>
              <input type="radio" name="mode" checked={mode === m.id} onChange={() => setAppearance({ mode: m.id })} />
              {m.label}
            </label>
          ))}
        </div>
      </fieldset>
      <fieldset>
        <legend>{msg.settings.language}</legend>
        <div className="segments">
          {LANGUAGES.map((l) => (
            <label key={l.id} lang={l.id}>
              <input type="radio" name="language" checked={look.language === l.id} onChange={() => setAppearance({ language: l.id })} />
              {l.label}
            </label>
          ))}
        </div>
      </fieldset>
      <ColourSettings look={look} />
      <p className="hint" role="status">
        {unsent
          ? msg.settings.aiNoCantBe
          : msg.settings.savedAutomaticallyAndKept}
      </p>
    </>
  );
}

function Compute() {
  const { isLocal, canRun } = useAccount();
  return (
    <>
      <TorchSetting />
      {isLocal || canRun ? <DeviceHere /> : <p className="hint">{msg.settings.workflowsDontRunOn}</p>}
      <ServerCompute />
    </>
  );
}

const DEVICES: { id: Device; label: string }[] = [
  { id: "auto", get label() { return msg.settings.automatic; } },
  { id: "gpu", label: "GPU" },
  { id: "cpu", label: "CPU" },
];

/** What runs on the server can use, if this computer is connected to one. */
function ServerCompute() {
  const sync = useSync();
  const found = sync?.server_compute;
  if (!found) return null;
  if (sync.server_runs) return <DeviceSetting place="there" title={msg.settings.neuralNetworksOnThe} found={found} />;
  return (
    <fieldset>
      <legend>{msg.settings.onTheServer}</legend>
      <p className="settings-value">{found.gpu ?? msg.settings.noGpu}</p>
      <p className="hint">{found.reason && `${found.reason}. `}{msg.settings.whatYouRunHere}</p>
    </fieldset>
  );
}

function DeviceHere() {
  const { isLocal } = useAccount();
  const compute = useQuery({ queryKey: ["compute"], queryFn: api.compute, staleTime: Infinity });
  const { data: found, isLoading } = compute;
  const torch = useInstallation()?.torch;
  if (torch?.changeable && !torch.version) return null; // nothing to choose yet
  return <>
    {compute.isError && <p className="error" role="alert">{msg.settings.couldNotDetectGpu(errorText(compute.error))} <button className="button" onClick={() => void compute.refetch()}>{msg.settings.tryAgain}</button></p>}
    <DeviceSetting place="here" title={isLocal ? msg.settings.neuralNetworksOnThis : msg.settings.neuralNetworksRunOn} found={found} isLoading={isLoading} />
  </>;
}

/** What all networks that run in this place train and predict on. */
function DeviceSetting({ place, title, found, isLoading }: { place: RunPlace; title: string; found?: Found; isLoading?: boolean }) {
  const queryClient = useQueryClient();
  const queryKey = ["device", place];
  const device = useQuery({ queryKey, queryFn: () => api.device(place) });
  const [error, setError] = useState("");
  const chosen = device.data?.device;

  async function choose(id: Device) {
    setError("");
    queryClient.setQueryData(queryKey, { device: id });
    try {
      await api.setDevice(id, place);
    } catch (e) {
      setError(errorText(e));
      void queryClient.invalidateQueries({ queryKey });
    }
  }

  return (
    <fieldset>
      <legend>{title}</legend>
      <div className="segments">
        {DEVICES.map(({ id, label }) => (
          <label key={id}>
            <input
              type="radio"
              name={`device-${place}`}
              checked={chosen === id}
              disabled={!device.data || (id === "gpu" && !!found?.reason && chosen !== "gpu")}
              onChange={() => void choose(id)}
            />
            {label}
          </label>
        ))}
      </div>
      <p className="hint">
        {isLoading
          ? msg.settings.lookingForAGpu
          : found?.gpu
            ? msg.settings.automaticUsesTheGpu(found.gpu)
            : found?.reason
              ? msg.settings.soAutomaticUsesThe(found.reason)
              : msg.settings.automaticUsesTheGpu2}{" "}{msg.settings.aChangeCountsFrom}
      </p>
      {(error || device.error) && (
        <p className="error" role="alert">
          {error || errorText(device.error)}
        </p>
      )}
    </fieldset>
  );
}

/** The colour a part has now, as the hex a colour input needs. Some follow another part. */
function colourNow(theme: Appearance["theme"], style: Record<string, string>, part: string): string {
  const probe = document.createElement("i");
  probe.dataset.theme = theme;
  for (const [name, value] of Object.entries(style)) probe.style.setProperty(name, value);
  probe.style.color = `var(--${part})`;
  document.body.append(probe);
  const rgb = getComputedStyle(probe).color.match(/[\d.]+/g) ?? [];
  probe.remove();
  return `#${[0, 1, 2].map((i) => Math.round(Number(rgb[i] ?? 0)).toString(16).padStart(2, "0")).join("")}`;
}

function ColourSettings({ look }: { look: Appearance }) {
  const { theme } = look;
  const dark = isDark(look);
  const now = useMemo(() => {
    const style = tokensOf(look, theme, dark ? "dark" : "light");
    return new Map(PARTS.map(({ id }) => [id, colourNow(theme, style, id)]));
  }, [look, theme, dark]);
  const own = look.colours[theme]?.[dark ? "dark" : "light"] ?? {};
  const count = Object.keys(own).length;
  return (
    <details className="colours">
      <summary>
        {msg.settings.yourOwnColours} <small>{count ? msg.settings.changed(count) : msg.settings.asInTheTheme}</small>
      </summary>
      <div>
        <p className="hint">
          {msg.settings.forIn(THEMES.find((t) => t.id === theme)!.label)} {dark ? "dark" : "light"}{msg.settings.everyThemeKeepsIts}
        </p>
        {PART_GROUPS.map((group) => (
          <section key={group.label} aria-label={group.label}>
            <h4>{group.label}</h4>
            {group.parts.map(({ id, label, note }) => {
              const colour = own[id];
              const warning = colour && hardToSee(id, colour, dark, own);
              return (
                <div className="colour-row" key={id}>
                  <label>
                    <input type="color" value={colour ?? now.get(id)} onChange={(e) => setColour(id, e.target.value)} />
                    <span>
                      {label}
                      <small className={warning ? "error" : undefined}>{warning || note}</small>
                    </span>
                  </label>
                  {colour && (
                    <button className="button quiet" aria-label={msg.settings.reset(label)} onClick={() => setColour(id, undefined)}>
                      {msg.settings.reset2}
                    </button>
                  )}
                </div>
              );
            })}
          </section>
        ))}
        {count > 1 && (
          <button className="button" onClick={() => setColours({})}>
            {msg.settings.resetAllOfThem}
          </button>
        )}
      </div>
    </details>
  );
}

const CABLES = {
  bench: "M90 68C112 68 108 100 130 100",
  circuit: "M90 68H106Q110 68 110 72V96Q110 100 114 100H130",
  metro: "M90 68H94L126 100H130",
  atelier: "M90 68C112 68 108 100 130 100",
};

/** A small editor drawn with the theme's own tokens, in the light or dark that is on now. */
function Sample({ theme, style }: { theme: Appearance["theme"]; style: CSSProperties }) {
  const grid = useId();
  const nodes = [
    { x: 16, y: 40, name: msg.settings.iris, carries: "data" },
    { x: 130, y: 72, name: msg.settings.train, carries: "model" },
  ];
  return (
    <svg className="sample" style={style} data-theme={theme} viewBox="0 0 220 132" aria-hidden="true">
      <pattern id={grid} width="14" height="14" patternUnits="userSpaceOnUse">
        {theme === "circuit" ? (
          <path className="rule" d="M14 0H0V14" />
        ) : theme === "metro" ? (
          <path className="rule" d="M7 5.5V8.5M5.5 7H8.5" />
        ) : (
          <circle className="dot" cx="7" cy="7" r="0.9" />
        )}
      </pattern>
      <rect className="sheet" width="220" height="132" />
      <rect width="220" height="132" fill={`url(#${grid})`} />
      <rect className="bar" width="220" height="16" />
      <path className="bar-line" d="M0 16H220" />
      <text className="bar-name" x="12" y="11.5">
        {msg.settings.aiNo}
      </text>
      <rect className="flow-bar" y="16" width="220" height="16" />
      <path className="flow-bar-line" d="M0 32H220" />
      <rect className="run" x="188" y="19" width="24" height="10" />
      <path className="cable" d={CABLES[theme]} />
      {nodes.map(({ x, y, name, carries }) => (
        <g key={name} className={`drawn-node ${carries}`} transform={`translate(${x} ${y})`}>
          <rect className="node" width="74" height="42" />
          <path className="head" d="M0 18V9A9 9 0 0 1 9 0H65A9 9 0 0 1 74 9V18z" />
          <text className="name" x="8" y="13">
            {name}
          </text>
          <rect className="node-line" width="74" height="42" />
        </g>
      ))}
      <circle className="drawn-node port data" cx="90" cy="68" r="3.4" />
      <circle className="drawn-node port data" cx="130" cy="100" r="3.4" />
    </svg>
  );
}
