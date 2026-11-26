import { NavLink } from "react-router-dom";
import Drawer from "./Drawer";
import Icon from "./Icon";
import { StatusBlock } from "./Status";

/** Phone sheet behind the tab bar's More tab: the pages that have no tab, and the status. */
export default function MoreSheet({ onClose }: { onClose: () => void }) {
  return (
    <Drawer title="More" onClose={onClose}>
      <nav className="more-nav" aria-label="More pages">
        <NavLink to="/watchlists" className="nv" onClick={onClose}><Icon name="star" />Watchlists</NavLink>
        <NavLink to="/accounts" className="nv" onClick={onClose}><Icon name="account" />Accounts</NavLink>
        <NavLink to="/settings" className="nv" onClick={onClose}><Icon name="settings" />Settings</NavLink>
      </nav>
      <StatusBlock checkable={false} />
    </Drawer>
  );
}
