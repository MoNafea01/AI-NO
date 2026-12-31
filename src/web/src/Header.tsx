import { msg } from "./i18n";
import { Link } from "react-router";
import { AccountMenu } from "./Account";
import { AppearanceMenu } from "./AppearanceMenu";
import { Icon } from "./icons";
import { showIntro } from "./intro";
import { RunsBell } from "./Notifications";

const GUIDE = () => msg.header.guide;

/** What the editor has at the end of its top bar. */
export function HeaderEnd() {
  return (
    <div className="header-end">
      {/* The guide also brings back a hidden introduction. */}
      <Link to="/guide" className="icon-button" aria-label={GUIDE()} title={GUIDE()} onClick={showIntro}>
        <Icon name="help" />
      </Link>
      <AppearanceMenu />
      <RunsBell />
      <AccountMenu />
    </div>
  );
}
