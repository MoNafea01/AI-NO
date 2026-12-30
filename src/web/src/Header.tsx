import { AccountMenu } from "./Account";
import { AppearanceMenu } from "./AppearanceMenu";
import { RunsBell } from "./Notifications";

/** What every page has at the end of its top bar. */
export function HeaderEnd() {
  return (
    <div className="header-end">
      <AppearanceMenu />
      <RunsBell />
      <AccountMenu />
    </div>
  );
}
