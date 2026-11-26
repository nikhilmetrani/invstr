import { useState } from "react";
import { Link } from "react-router-dom";
import type { AccountKind, OverviewAccount, OverviewTotals } from "../../api";
import { plural, price, signedPrice } from "../../format";
import { marketOpen } from "../../market";
import Spark from "../Spark";

type SortKey = "total" | "today" | "since";
const FIELD: Record<SortKey, "total_cad" | "today_change_cad" | "since_start_cad"> =
  { total: "total_cad", today: "today_change_cad", since: "since_start_cad" };
const HEADS: { key: SortKey; label: string; cls: string }[] = [
  { key: "total", label: "Value", cls: "" }, { key: "today", label: "Today", cls: "" },
  { key: "since", label: "Since start", cls: "hide-phone" },
];
const GROUPS: { kind: AccountKind; label: string }[] = [{ kind: "INVESTING", label: "Investing" }, { kind: "DAY", label: "Day trading" }];

const tone = (v: string) => (Number(v) < 0 ? "dn" : Number(v) > 0 ? "up" : "");

/** The one-line status of an account, by kind. */
export function statusText(a: OverviewAccount): string {
  if (a.day) {
    if (a.day.loss_hit) return "Loss limit hit";
    return `${a.day.open}/${a.day.open_limit} open · ${a.day.trades}/${a.day.trades_limit} trades`;
  }
  const i = a.investing;
  if (!i) return "";
  const parts = [];
  if (i.holdings) parts.push(plural(i.holdings, "holding"));
  if (i.orders) parts.push(`${plural(i.orders, "order")} waiting`);
  if (i.auto_trade) parts.push("auto trading");
  return parts.join(" · ");
}

export default function AccountsTable({ accounts, groups, kinds }: {
  accounts: OverviewAccount[]; groups: Record<AccountKind, OverviewTotals & { count: number }>; kinds: AccountKind[];
}) {
  const [sort, setSort] = useState<{ key: SortKey; dir: "asc" | "desc" }>({ key: "total", dir: "desc" });
  const [collapsed, setCollapsed] = useState<Set<AccountKind>>(new Set());
  const live = marketOpen(new Date());
  const toggle = (k: AccountKind) => setCollapsed((s) => { const n = new Set(s); if (!n.delete(k)) n.add(k); return n; });
  const order = (list: OverviewAccount[]) => [...list].sort((x, y) => {
    const d = Number(x[FIELD[sort.key]]) - Number(y[FIELD[sort.key]]);
    return sort.dir === "asc" ? d : -d;
  });

  return (
    <div className="tbl-wrap"><table className="tbl accounts-tbl" role="table" aria-label="Accounts">
      <thead role="rowgroup">
        <tr role="row">
          <th scope="col" role="columnheader">Account</th>
          <th scope="col" role="columnheader" className="hide-phone">Status</th>
          {HEADS.map((h) => (
            <th key={h.key} scope="col" role="columnheader" className={`n col-${h.key} ${h.cls}`}
              aria-sort={sort.key === h.key ? (sort.dir === "asc" ? "ascending" : "descending") : "none"}>
              <button type="button" className="sortbtn"
                onClick={() => setSort(sort.key === h.key ? { key: h.key, dir: sort.dir === "asc" ? "desc" : "asc" } : { key: h.key, dir: "desc" })}>
                {h.label}{sort.key === h.key ? (sort.dir === "asc" ? " ▲" : " ▼") : ""}
              </button>
            </th>
          ))}
          <th scope="col" role="columnheader" className="hide-phone">30 days</th>
        </tr>
      </thead>
      {GROUPS.filter((g) => kinds.includes(g.kind)).map((g) => {
        const rows = accounts.filter((a) => a.kind === g.kind);
        if (!rows.length) return null;
        const sub = groups[g.kind];
        const open = !collapsed.has(g.kind);
        return (
          <tbody key={g.kind} role="rowgroup">
            <tr className="grp" role="row">
              <th scope="rowgroup" role="rowheader" className="grp-name">
                <button type="button" className="groupbtn" aria-expanded={open} onClick={() => toggle(g.kind)}>
                  <span aria-hidden="true">{open ? "▾" : "▸"}</span> {g.label}<span className="sr-only">, {plural(sub.count, "account")}</span>
                  <span className="faint" aria-hidden="true"> {sub.count}</span>
                </button>
              </th>
              <td role="cell" className="hide-phone" />
              <td role="cell" className="n col-total">{price(sub.total_cad)}</td>
              <td role="cell" className={`n col-today ${tone(sub.today_change_cad)}`}>{signedPrice(sub.today_change_cad)}</td>
              <td role="cell" className={`n hide-phone ${tone(sub.since_start_cad)}`}>{signedPrice(sub.since_start_cad)}</td>
              <td role="cell" className="hide-phone" />
            </tr>
            {open && order(rows).map((a) => (
              <tr key={a.id} role="row">
                <th scope="row" role="rowheader">
                  <Link to={`/a/${a.id}`}>{a.name}</Link>
                  {g.kind === "DAY" && live && <><span className="dot" aria-hidden="true" /><span className="sr-only"> live</span></>}
                  {(a.plan_items > 0 || a.day?.loss_hit) && <><span className="dot warn" aria-hidden="true" /><span className="sr-only"> needs attention</span></>}
                </th>
                <td role="cell" className="hide-phone mute">{statusText(a)}</td>
                <td role="cell" className="n col-total">{price(a.total_cad)}</td>
                <td role="cell" className={`n col-today ${tone(a.today_change_cad)}`}>{signedPrice(a.today_change_cad)}</td>
                <td role="cell" className={`n hide-phone ${tone(a.since_start_cad)}`}>{signedPrice(a.since_start_cad)}</td>
                <td role="cell" className="hide-phone"><Spark values={a.spark} /></td>
              </tr>
            ))}
          </tbody>
        );
      })}
    </table></div>
  );
}
