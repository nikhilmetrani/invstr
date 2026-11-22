import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { actOnSignal, skipSignal, type ActOverrides, type SignalRow } from "../api";
import { gain, money, price } from "../format";

/** "today's close" for the latest run's signals, else the date and how long ago. */
export function signalAge(s: SignalRow, latest: string | undefined): string {
  if (latest !== undefined && s.run_date === latest) return "today's close";
  const n = s.run_days_ago;
  if (!n) return s.run_date;
  return `${s.run_date} · ${n} trading day${n === 1 ? "" : "s"} ago`;
}

function StockCell({ s, latest }: { s: SignalRow; latest: string | undefined }) {
  return (
    <td>
      <span>{s.ticker}</span>
      {s.late && <span className="tag">late · {s.run_date}</span>}
      <div className="muted small">{signalAge(s, latest)}</div>
    </td>
  );
}

function BuyRow({ s, latest }: { s: SignalRow; latest: string | undefined }) {
  const qc = useQueryClient();
  const [adjusting, setAdjusting] = useState(false);
  const [risk, setRisk] = useState("");
  const [conc, setConc] = useState("");
  const done = () => qc.invalidateQueries({ queryKey: ["dashboard"] });
  const act = useMutation({
    mutationFn: () => {
      const o: ActOverrides = {};
      if (adjusting && risk.trim()) o.risk_pct = risk.trim();
      if (adjusting && conc.trim()) o.concentration_pct = conc.trim();
      return actOnSignal(s.id, o);
    },
    onSuccess: done,
    onError: (e) => { if ((e as { status?: number }).status === 409) done(); },
  });
  const skip = useMutation({
    mutationFn: () => skipSignal(s.id),
    onSuccess: done,
    onError: (e) => { if ((e as { status?: number }).status === 409) done(); },
  });
  const err = (act.error ?? skip.error) as Error | null;
  return (
    <>
      <tr className={s.fundable ? "" : "dim"}>
        <StockCell s={s} latest={latest} />
        <td>{s.strategy_name}</td>
        <td>{price(s.close, s.currency)}</td>
        <td>{s.indicator_value === null ? "" : s.indicator_value.toFixed(1)}</td>
        <td>{s.sizing ? price(s.sizing.stop_price, s.currency) : ""}</td>
        <td>{s.sizing?.shares ?? ""}</td>
        <td>{s.cost_cad ? money(s.cost_cad, "CAD") : ""}</td>
        <td className="actions">
          {!s.fundable && s.unfundable_reason && <span className="tag warn">{s.unfundable_reason}</span>}
          <button className="primary" disabled={act.isPending} onClick={() => act.mutate()}>Paper buy</button>
          <button className="link" onClick={() => setAdjusting(!adjusting)}>adjust</button>
          <button className="link" disabled={skip.isPending} onClick={() => skip.mutate()}>Skip</button>
        </td>
      </tr>
      {(adjusting || err) && (
        <tr className="sub">
          <td colSpan={8}>
            {adjusting && (
              <>
                <label>Risk % <input inputMode="decimal" value={risk} onChange={(e) => setRisk(e.target.value)} /></label>{" "}
                <label>Concentration % <input inputMode="decimal" value={conc} onChange={(e) => setConc(e.target.value)} /></label>{" "}
                <span className="muted">applies to this trade only</span>
              </>
            )}
            {err && <span className="error"> {err.message}</span>}
          </td>
        </tr>
      )}
    </>
  );
}

function SellRow({ s, latest, onHold }: { s: SignalRow; latest: string | undefined; onHold: () => void }) {
  const qc = useQueryClient();
  const done = () => qc.invalidateQueries({ queryKey: ["dashboard"] });
  const act = useMutation({
    mutationFn: () => actOnSignal(s.id),
    onSuccess: done,
    onError: (e) => { if ((e as { status?: number }).status === 409) done(); },
  });
  const err = act.error as Error | null;
  return (
    <>
      <tr>
        <StockCell s={s} latest={latest} />
        <td>{s.strategy_name}{s.indicator_value !== null && ` · RSI ${s.indicator_value.toFixed(1)}`}</td>
        <td>{s.shares}</td>
        <td>{s.unrealized_pnl ? gain(s.unrealized_pnl, s.currency) : ""}</td>
        <td className="actions">
          <button className="primary" disabled={act.isPending} onClick={() => act.mutate()}>Paper sell</button>
          <button className="link" onClick={onHold}>Hold</button>
        </td>
      </tr>
      {err && <tr className="sub"><td colSpan={5} className="error">{err.message}</td></tr>}
    </>
  );
}

export default function SignalTable({ kind, signals, latest }: {
  kind: "buy" | "sell"; signals: SignalRow[]; latest?: string;
}) {
  const [held, setHeld] = useState<Set<number>>(new Set());
  const rows = signals.filter((s) => !held.has(s.id));
  if (rows.length === 0) return <p className="muted">None.</p>;
  return (
    <div className="scroll">
      {kind === "buy" ? (
        <table>
          <thead>
            <tr><th>Stock</th><th>Strategy</th><th>Close</th><th>RSI</th><th>Stop</th><th>Shares</th><th>Cost (CAD)</th><th></th></tr>
          </thead>
          <tbody>{rows.map((s) => <BuyRow key={s.id} s={s} latest={latest} />)}</tbody>
        </table>
      ) : (
        <table>
          <thead><tr><th>Stock</th><th>Reason</th><th>Shares</th><th>Gain</th><th></th></tr></thead>
          <tbody>
            {rows.map((s) => (
              <SellRow key={s.id} s={s} latest={latest} onHold={() => setHeld(new Set(held).add(s.id))} />
            ))}
          </tbody>
        </table>
      )}
    </div>
  );
}
