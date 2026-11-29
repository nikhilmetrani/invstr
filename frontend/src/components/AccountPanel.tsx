import { useId, useState, type FormEvent } from "react";
import { Button, Notice, Seg } from "./ui";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import {
  convert, deleteAccount, deposit, getAccountSettings, getDayStrategies, getDaySettings, getStrategiesFull,
  getDayScans, getWatchlists, patchDaySettings, patchAccount,
  type AccountKind, type AccountSettings, type Currency, type DaySettings, type FxFeeKind,
} from "../api";
import { describeDayStrategy } from "../dayStrategyText";
import { describeStrategy } from "../strategyText";
import DayLimitsFields, { DEFAULT_LIMITS, limitsBody, limitsFrom, validateLimits, type DayLimits } from "./DayLimitsFields";
import { DrawerActions } from "./Drawer";
import Icon from "./Icon";
import MultiPick from "./MultiPick";
import StocksSetting, { pickedToday } from "./StocksSetting";
import SinglePick from "./SinglePick";

type Form = Omit<AccountSettings, "strategy_ids"> & { strategy_ids: number[] };
/** A strategy of the account's kind, with its rules in words. */
interface PickRow { id: number; name: string; text: string }

function validate(f: Form): string | null {
  if (!f.name.trim()) return "Name is required";
  for (const [label, v] of [["Risk %", f.risk_pct], ["Concentration %", f.concentration_pct], ["Stop %", f.stop_pct]] as const)
    if (!(Number(v) > 0 && Number(v) <= 100)) return `${label} must be between 0 and 100`;
  if (!(Number(f.commission_per_trade) >= 0) || f.commission_per_trade === "") return "Commission must be 0 or more";
  const fee = Number(f.fx_fee_value);
  if (f.fx_fee_value === "" || !(fee >= 0)) return "FX fee must be 0 or more";
  if (f.fx_fee_kind === "PCT" && fee > 100) return "FX fee percent must be between 0 and 100";
  if (f.short_enabled) {
    if (f.short_margin_pct === "" || !(Number(f.short_margin_pct) >= 0)) return "Extra margin must be 0 or more";
    if (f.borrow_fee_pct === "" || !(Number(f.borrow_fee_pct) >= 0)) return "Borrow fee must be 0 or more";
    if (!(Number(f.short_stop_pct) > 0 && Number(f.short_stop_pct) <= 100)) return "Short stop % must be between 0 and 100";
    if (f.max_short_pct !== null && !(Number(f.max_short_pct) > 0 && Number(f.max_short_pct) <= 100)) return "Max in shorts must be between 0 and 100 (empty for no cap)";
  }
  if (f.scan_on && f.scan_markets.length === 0) return "Pick at least one market for the morning scan";
  if (!(Number.isInteger(f.scan_top_n) && f.scan_top_n >= 1 && f.scan_top_n <= 50)) return "Scan picks a day must be from 1 to 50";
  return null;
}

function Num({ label, k, f, set }: { label: string; k: keyof Form; f: Form; set: (f: Form) => void }) {
  return (
    <label className="fld">{label}
      <input type="number" step="any" min="0" value={String(f[k])} onChange={(e) => set({ ...f, [k]: e.target.value })} />
    </label>
  );
}

/** `strategies` are the non-archived ones of the account's kind; assigned archived ids stay in `strategy_ids` untouched.
 * `day` is set for a day-trading account, whose limits save together with the rest. */
function SettingsPanel({ id, s, strategies, day }: { id: number; s: AccountSettings; strategies: PickRow[]; day?: DaySettings }) {
  const qc = useQueryClient();
  const [f, setF] = useState<Form>(s);
  const [limits, setLimits] = useState<DayLimits>(() => (day ? limitsFrom(day) : DEFAULT_LIMITS));
  const [localError, setLocalError] = useState<string | null>(null);
  const formId = useId();
  const lists = useQuery({ queryKey: ["watchlists"], queryFn: getWatchlists });
  const scans = useQuery({ queryKey: ["day-scans"], queryFn: getDayScans, enabled: f.scan_on, retry: false });
  const save = useMutation({
    mutationFn: async () => {
      const saved = await patchAccount(id, f);
      if (day) await patchDaySettings(id, limitsBody(limits));
      return saved;
    },
    onSuccess: () => {
      for (const k of ["accounts", "summary", "account-settings", "compare", "strategies", "dashboard", "day-settings", "day-live"]) qc.invalidateQueries({ queryKey: [k] });
    },
  });
  const submit = (e: FormEvent) => {
    e.preventDefault();
    const err = validate(f) ?? (day ? validateLimits(limits) : null);
    setLocalError(err);
    if (!err) save.mutate();
  };
  const kind = (k: FxFeeKind) => setF({ ...f, fx_fee_kind: k });
  const toggle = (sid: number) => setF({
    ...f, strategy_ids: f.strategy_ids.includes(sid) ? f.strategy_ids.filter((x) => x !== sid) : [...f.strategy_ids, sid],
  });
  return (
    <form id={formId} onSubmit={submit} aria-label={`Settings for ${s.name}`}>
      <DrawerActions>
        <Button kind="primary" type="submit" form={formId} disabled={save.isPending}><Icon name="save" />Save</Button>
        <Link className="btn btn-secondary" to={`/accounts/${id}/import`}><Icon name="upload" />Import holdings</Link>
      </DrawerActions>
      {localError && <p className="error" role="alert">{localError}</p>}
      {save.isError && <p className="error" role="alert">{save.error.message}</p>}
      {save.isSuccess && !localError && <p className="muted">Saved.</p>}
      <label className="fld">Name
        <input type="text" value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} /></label>
      <label className="fld">Platform
        <input type="text" value={f.platform} onChange={(e) => setF({ ...f, platform: e.target.value })} /></label>
      {lists.data ? (
        <StocksSetting kind="account" lists={lists.data} value={f} onChange={(v) => setF({ ...f, ...v })}
          todayPicks={scans.data ? pickedToday(f, scans.data) : undefined} />
      ) : lists.isError ? <p className="error" role="alert">Could not load watchlists: {lists.error.message}</p>
        : <p className="muted">Loading stocks…</p>}
      <p className="muted small" data-testid="account-strategies">Strategies on it: {
        strategies.filter((st) => f.strategy_ids.includes(st.id)).map((st) => st.name).join(", ") || "none"}</p>
      <Num label="Risk %" k="risk_pct" f={f} set={setF} />
      <Num label="Concentration %" k="concentration_pct" f={f} set={setF} />
      <Num label="Stop %" k="stop_pct" f={f} set={setF} />
      <Num label="Commission per trade (CAD)" k="commission_per_trade" f={f} set={setF} />
      <div className="fld" role="group" aria-label="FX fee">
        <span>FX fee</span>
        <span className="row" style={{ margin: 0, flexWrap: "nowrap" }}>
          <Seg label="FX fee type" value={f.fx_fee_kind} onChange={kind}
            options={[{ value: "PCT", label: "Percent" }, { value: "FIXED", label: "Fixed amount" }]} />
          <input type="number" step="any" min="0" aria-label="FX fee value" value={f.fx_fee_value}
            onChange={(e) => setF({ ...f, fx_fee_value: e.target.value })} />
          <span className="muted" data-testid="fx-suffix">{f.fx_fee_kind === "PCT" ? "%" : "CAD"}</span>
        </span>
      </div>
      <div className="fld">
        <span>Automatic trading</span>
        <label><input type="checkbox" checked={f.auto_trade}
          onChange={(e) => setF({ ...f, auto_trade: e.target.checked })} /> Trade signals automatically</label>
      </div>
      <div role="group" aria-label="Shorting">
        <h4>Shorting</h4>
        <div className="fld">
          <span>Short selling</span>
          <label><input type="checkbox" checked={f.short_enabled}
            onChange={(e) => setF({ ...f, short_enabled: e.target.checked })} /> Allow short selling</label>
        </div>
        {f.short_enabled && (
          <>
            <Num label="Extra margin (% of short value)" k="short_margin_pct" f={f} set={setF} />
            <Num label="Borrow fee (% / year)" k="borrow_fee_pct" f={f} set={setF} />
            <Num label="Short stop (% above entry)" k="short_stop_pct" f={f} set={setF} />
            <label className="fld">Max in shorts (% of value)
              <input type="number" step="any" min="0" placeholder="No cap" value={f.max_short_pct ?? ""}
                onChange={(e) => setF({ ...f, max_short_pct: e.target.value === "" ? null : e.target.value })} />
            </label>
            <Notice title="Margin call:">{" "}{day
              ? "if a short's loss uses up its extra margin, it is bought back at the next minute's open."
              : "if a short's loss uses up its extra margin, the daily run buys it back at the next open and notes it in the run."}</Notice>
          </>
        )}
      </div>
      {day && <DayLimitsFields value={limits} onChange={setLimits} />}
      <div className="fld-col">
        <span className="lbl">Strategies</span>
        <MultiPick label="Strategies" noun="strategies" placeholder="No strategies" sheetTitle="Strategies on this account"
          items={strategies.map((st) => ({ id: st.id, label: st.name, detail: st.text || undefined }))}
          selected={f.strategy_ids} onToggle={(sid) => toggle(sid)} onClear={() => setF({ ...f, strategy_ids: [] })} />
        <span className="help">{day ? "Only day-trading strategies can run on this account." : "Signals from these strategies show on this account\u2019s Home."}</span>
      </div>
    </form>
  );
}

function CashForms({ id }: { id: number }) {
  const qc = useQueryClient();
  const [amt, setAmt] = useState("");
  const [cAmt, setCAmt] = useState("");
  const [dir, setDir] = useState<"CAD-USD" | "USD-CAD">("CAD-USD");
  const refresh = () => { for (const k of ["summary", "dashboard", "ledger"]) qc.invalidateQueries({ queryKey: [k] }); };
  const dep = useMutation({ mutationFn: () => deposit(id, amt), onSuccess: () => { setAmt(""); refresh(); } });
  const conv = useMutation({
    mutationFn: () => {
      const [from_ccy, to_ccy] = dir.split("-") as Currency[];
      return convert(id, { from_ccy, to_ccy, amount: cAmt, amount_is: "from" });
    },
    onSuccess: () => { setCAmt(""); refresh(); },
  });
  return (
    <div>
      <form className="row" onSubmit={(e) => { e.preventDefault(); if (amt) dep.mutate(); }}>
        <label>Deposit (CAD) <input type="number" step="any" min="0" aria-label="Deposit amount" value={amt}
          onChange={(e) => setAmt(e.target.value)} /></label>
        <Button kind="primary" type="submit" disabled={dep.isPending}><Icon name="plus" />Deposit</Button>
      </form>
      {dep.isError && <p className="error" role="alert">{dep.error.message}</p>}
      {dep.isSuccess && <p className="muted">Deposited.</p>}
      <form className="row" onSubmit={(e) => { e.preventDefault(); if (cAmt) conv.mutate(); }}>
        <span>Convert</span>
        <SinglePick<typeof dir> size="inline" label="Direction" value={dir} onChange={setDir}
          options={[{ value: "CAD-USD", label: "CAD to USD" }, { value: "USD-CAD", label: "USD to CAD" }]} />
        <input type="number" step="any" min="0" aria-label="Convert amount" value={cAmt} onChange={(e) => setCAmt(e.target.value)} />
        <Button kind="primary" type="submit" disabled={conv.isPending}><Icon name="refresh" />Convert</Button>
      </form>
      {conv.isError && <p className="error" role="alert">{conv.error.message}</p>}
      {conv.isSuccess && <p className="muted">Converted.</p>}
    </div>
  );
}

function DeleteAccount({ id, name, onDone }: { id: number; name: string; onDone: () => void }) {
  const qc = useQueryClient();
  const [asking, setAsking] = useState(false);
  const del = useMutation({
    mutationFn: () => deleteAccount(id),
    onSuccess: async () => { onDone(); await qc.invalidateQueries(); },
  });
  return (
    <DrawerActions>
      <span className="spacer" role={asking ? "group" : undefined} aria-label={asking ? "Delete account" : undefined}>
        {!asking ? (
          <Button kind="quiet" size="sm" className="quiet-danger" onClick={() => setAsking(true)}><Icon name="trash" />Delete account</Button>
        ) : (
          <span className="confirm">
            <p className="small">Delete <b>{name}</b>? Its cash, holdings, orders, trades and value history are removed for good.
              Signals and watchlists stay.</p>
            <Button kind="danger" disabled={del.isPending} onClick={() => del.mutate()}>
              <Icon name="trash" />{del.isPending ? "Deleting…" : `Delete ${name}`}</Button>
            <Button kind="quiet" size="sm" onClick={() => setAsking(false)}><Icon name="x" />Cancel</Button>
            {del.isError && <p className="error" role="alert">{del.error.message}</p>}
          </span>
        )}
      </span>
    </DrawerActions>
  );
}

export default function AccountPanel({ id, name, kind, onDeleted }: { id: number; name: string; kind: AccountKind; onDeleted: () => void }) {
  const [cash, setCash] = useState(false);
  const isDay = kind === "DAY";
  const settings = useQuery({ queryKey: ["account-settings", id], queryFn: () => getAccountSettings(id) });
  const daySettings = useQuery({ queryKey: ["day-settings", id], queryFn: () => getDaySettings(id), enabled: isDay });
  const strategies = useQuery({
    queryKey: ["strategies", isDay ? "day" : "investing-active"],
    queryFn: async (): Promise<PickRow[]> => isDay
      ? (await getDayStrategies(false)).map((r) => ({ id: r.id, name: r.name, text: r.rules_text ?? describeDayStrategy(r.definition) }))
      : (await getStrategiesFull(false)).map((r) => ({ id: r.id, name: r.name, text: r.definition ? describeStrategy(r.definition) : "" })),
  });
  return (
    <div>
      {settings.isPending || strategies.isPending || (isDay && daySettings.isPending) ? <p className="muted">Loading…</p>
        : settings.isError ? <p className="error" role="alert">{settings.error.message}</p>
        : isDay && daySettings.isError ? <p className="error" role="alert">{daySettings.error.message}</p>
        : <SettingsPanel id={id} s={settings.data} strategies={strategies.data ?? []} day={daySettings.data} />}
      <div className="drawer-sec">
        <Button kind="quiet" size="sm" onClick={() => setCash(!cash)}><Icon name="plus" />Deposit or convert cash</Button>
        {cash && <CashForms id={id} />}
      </div>
      <DeleteAccount id={id} name={name} onDone={onDeleted} />
    </div>
  );
}
