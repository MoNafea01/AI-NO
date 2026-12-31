import { setAppearance, useAppearance } from "./appearance";
import { Icon } from "./icons";
import { LANGUAGES, msg } from "./i18n";

/** One press to the other language, which the button names in its own words. */
export function LanguageButton({ labelled = false }: { labelled?: boolean }) {
  const { language } = useAppearance();
  const other = LANGUAGES.find((l) => l.id !== language)!;
  const title = `${msg.settings.language}: ${other.label}`;
  return (
    <button className={labelled ? "rail-item" : "icon-button"} aria-label={title} title={title} onClick={() => setAppearance({ language: other.id })}>
      <Icon name="globe" />
      {labelled && <span className="rail-label" lang={other.id}>{other.label}</span>}
    </button>
  );
}
