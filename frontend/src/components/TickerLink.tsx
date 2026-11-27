import { Link } from "react-router-dom";
import { stockPath } from "../stockPath";
import Icon from "./Icon";

/** A ticker that opens the stock page. It stops the click so a row or card around it does not also act.
 *  With `currency` the link is the ticker slug; without it the id form, which the page redirects to the slug.
 *  `icon` shows an eye instead of the ticker text, for rows whose ticker already sits in a button (named "View <ticker>"). */
export default function TickerLink({ symbolId, ticker, icon, currency, exchange }: { symbolId: number; ticker: string; icon?: boolean; currency?: string | null; exchange?: string | null }) {
  return (
    <Link className={icon ? "ticker-link ticker-icon" : "ticker-link"} to={currency ? stockPath({ ticker, currency, exchange }) : `/stocks/${symbolId}`} aria-label={icon ? `View ${ticker}` : undefined}
      title={icon ? `View ${ticker}` : undefined} onClick={(e) => e.stopPropagation()}>
      {icon ? <Icon name="eye" /> : ticker}
    </Link>
  );
}
