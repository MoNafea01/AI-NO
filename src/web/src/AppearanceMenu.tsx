import { msg } from "./i18n";
import { useEffect, useRef, useState } from "react";
import { MODES, setAppearance, THEMES, tokensOf, useAppearance } from "./appearance";
import { Icon } from "./icons";
import { SettingsDialog } from "./Settings";

const TEXT = { get title() { return msg.appearanceMenu.appearance; }, get theme() { return msg.appearanceMenu.theme; }, get mode() { return msg.appearanceMenu.lightOrDark; }, get more() { return msg.appearanceMenu.moreColours; } };

/** The look of the app, one press away: the themes, and light or dark. Own colours are in the settings. */
export function AppearanceMenu({ labelled = false }: { labelled?: boolean }) {
  const look = useAppearance();
  const [open, setOpen] = useState(false);
  const [settings, setSettings] = useState(false);
  const root = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!open) return;
    root.current?.querySelector<HTMLInputElement>("input:checked")?.focus();
    const outside = (e: PointerEvent) => {
      if (!root.current?.contains(e.target as Node)) setOpen(false);
    };
    document.addEventListener("pointerdown", outside);
    return () => document.removeEventListener("pointerdown", outside);
  }, [open]);

  return (
    <>
      <div
        className="appearance"
        ref={root}
        onKeyDown={(e) => {
          if (e.key !== "Escape" || !open) return;
          e.stopPropagation();
          setOpen(false);
          root.current!.querySelector("button")?.focus();
        }}
        onBlur={(e) => {
          // A press on a card moves the focus nowhere first; only leaving for something else closes it.
          if (e.relatedTarget && !e.currentTarget.contains(e.relatedTarget as Node)) setOpen(false);
        }}
      >
        <button className={labelled ? "rail-item" : "icon-button"} aria-label={TEXT.title} title={TEXT.title} aria-expanded={open} onClick={() => setOpen(!open)}>
          <Icon name="palette" />
          {labelled && <span className="rail-label">{TEXT.title}</span>}
          {labelled && <span className="swatch-dots" aria-hidden="true"><i /><i /><i /></span>}
        </button>
        {open && (
          <section className="appearance-panel" aria-label={TEXT.title}>
            <fieldset>
              <legend>{TEXT.mode}</legend>
              <div className="segments">
                {MODES.map((m) => (
                  <label key={m.id}>
                    <input type="radio" name="quick-mode" checked={look.mode === m.id} onChange={() => setAppearance({ mode: m.id })} />
                    {m.label}
                  </label>
                ))}
              </div>
            </fieldset>
            <fieldset>
              <legend>{TEXT.theme}</legend>
              <div className="swatches">
                {THEMES.map((t) => (
                  <label key={t.id}>
                    <input type="radio" name="quick-theme" checked={look.theme === t.id} onChange={() => setAppearance({ theme: t.id })} />
                    <span className="swatch-dots" data-theme={t.id} style={tokensOf(look, t.id)} aria-hidden="true">
                      <i />
                      <i />
                      <i />
                    </span>
                    {t.label}
                  </label>
                ))}
              </div>
            </fieldset>
            <button
              className="link"
              onClick={() => {
                setOpen(false);
                setSettings(true);
              }}
            >
              {TEXT.more}
            </button>
          </section>
        )}
      </div>
      {settings && <SettingsDialog first="personalization" onClose={() => setSettings(false)} />}
    </>
  );
}
