import { useState } from "react";
import { Link } from "react-router-dom";
import type { AccountKind, OverviewAccount, OverviewTotals } from "../../api";
import { price, signedPrice } from "../../format";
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
const plural = (n: number, one: string, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;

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
    <table className="alltable">
      <thead>
        <tr>
          <th scope="col">Account</th>
          <th scope="col" className="hide-phone">Status</th>
          {HEADS.map((h) => (
            <th key={h.key} scope="col" className={`num ${h.cls}`}
              aria-sort={sort.key === h.key ? (sort.dir === "asc" ? "ascending" : "descending") : "none"}>
              <button type="button" className="sortbtn"
                onClick={() => setSort(sort.key === h.key ? { key: h.key, dir: sort.dir === "asc" ? "desc" : "asc" } : { key: h.key, dir: "desc" })}>
                {h.label}{sort.key === h.key ? (sort.dir === "asc" ? " ▲" : " ▼") : ""}
              </button>
            </th>
          ))}
          <th scope="col" className="hide-phone">30 days</th>
          <th scope="col"><span className="sr-only">Needs attention</span></th>
        </tr>
      </thead>
      {GROUPS.filter((g) => kinds.includes(g.kind)).map((g) => {
        const rows = accounts.filter((a) => a.kind === g.kind);
        if (!rows.length) return null;
        const sub = groups[g.kind];
        const open = !collapsed.has(g.kind);
        return (
          <tbody key={g.kind}>
            <tr className="grouprow">
              <th scope="rowgroup">
                <button type="button" className="groupbtn" aria-expanded={open} onClick={() => toggle(g.kind)}>
                  <span aria-hidden="true">{open ? "▾" : "▸"}</span> {g.label}<span className="sr-only">, {plural(sub.count, "account")}</span>
                  <span className="muted" aria-hidden="true"> {sub.count}</span>
                </button>
              </th>
              <td className="hide-phone" />
              <td className="num">{price(sub.total_cad)}</td>
              <td className={`num ${tone(sub.today_change_cad)}`}>{signedPrice(sub.today_change_cad)}</td>
              <td className={`num hide-phone ${tone(sub.since_start_cad)}`}>{signedPrice(sub.since_start_cad)}</td>
              <td className="hide-phone" /><td />
            </tr>
            {open && order(rows).map((a) => (
              <tr key={a.id}>
                <th scope="row">
                  <Link to={`/a/${a.id}`}>{a.name}</Link>
                  {g.kind === "DAY" && live && <><span className="dot" aria-hidden="true" /><span className="sr-only"> live</span></>}
                </th>
                <td className="hide-phone muted">{statusText(a)}</td>
                <td className="num">{price(a.total_cad)}</td>
                <td className={`num ${tone(a.today_change_cad)}`}>{signedPrice(a.today_change_cad)}</td>
                <td className={`num hide-phone ${tone(a.since_start_cad)}`}>{signedPrice(a.since_start_cad)}</td>
                <td className="hide-phone"><Spark values={a.spark} /></td>
                <td>{(a.plan_items > 0 || a.day?.loss_hit) && <><span className="dot warn" aria-hidden="true" /><span className="sr-only">Needs attention</span></>}</td>
              </tr>
            ))}
          </tbody>
        );
      })}
    </table>
  );
}
