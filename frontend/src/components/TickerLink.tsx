import { Link } from "react-router-dom";
import Icon from "./Icon";

/** A ticker that opens the stock page. It stops the click so a row or card around it does not also act.
 *  `icon` shows an eye instead of the ticker text, for rows whose ticker already sits in a button (named "View <ticker>"). */
export default function TickerLink({ symbolId, ticker, icon }: { symbolId: number; ticker: string; icon?: boolean }) {
  return (
    <Link className={icon ? "ticker-link ticker-icon" : "ticker-link"} to={`/stocks/${symbolId}`} aria-label={icon ? `View ${ticker}` : undefined}
      title={icon ? `View ${ticker}` : undefined} onClick={(e) => e.stopPropagation()}>
      {icon ? <Icon name="eye" /> : ticker}
    </Link>
  );
}
