import { useId, useState, type FormEvent } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import {
  convert, createAccount, deleteAccount, deposit, getAccountSettings, getDayStrategies, getDaySettings, getStrategiesFull, getSummary,
  getDayScans, getWatchlists, patchDaySettings, patchAccount,
  type AccountKind, type AccountSettings, type Currency, type DaySettings, type FxFeeKind,
} from "../api";
import { money, pct } from "../format";
import { describeDayStrategy } from "../dayStrategyText";
import { describeStrategy } from "../strategyText";
import ByClaude from "../components/ByClaude";
import DayLimitsFields, { DEFAULT_LIMITS, limitsBody, limitsFrom, validateLimits, type DayLimits } from "../components/DayLimitsFields";
import Drawer, { DrawerActions } from "../components/Drawer";
import Icon from "../components/Icon";
import PageHeader from "../components/PageHeader";
import StocksSetting, { pickedToday } from "../components/StocksSetting";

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
      for (const k of ["accounts", "summary", "account-settings", "compare", "strategies", "day-settings", "day-live"]) qc.invalidateQueries({ queryKey: [k] });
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
        <button className="primary" type="submit" form={formId} disabled={save.isPending}><Icon name="save" />Save</button>
        <Link className="ghost" to={`/accounts/${id}/import`}><Icon name="upload" />Import holdings</Link>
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
          <span className="seg" style={{ margin: 0 }}>
            <button type="button" className={f.fx_fee_kind === "PCT" ? "on" : ""} aria-pressed={f.fx_fee_kind === "PCT"}
              onClick={() => kind("PCT")}>Percent</button>
            <button type="button" className={f.fx_fee_kind === "FIXED" ? "on" : ""} aria-pressed={f.fx_fee_kind === "FIXED"}
              onClick={() => kind("FIXED")}>Fixed amount</button>
          </span>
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
      {day && <DayLimitsFields value={limits} onChange={setLimits} />}
      <div className="pick" role="group" aria-label="Strategies">
        <span className="pick-title">Strategies</span>
        <span className="muted small">{day ? "Only day-trading strategies can run on this account." : "Signals from the ticked strategies show on this account\u2019s Home."}</span>
        <ul className="pick-list">
          {strategies.map((st) => (
            <li key={st.id}>
              <label className="pick-row">
                <input type="checkbox" checked={f.strategy_ids.includes(st.id)} onChange={() => toggle(st.id)} />
                <span>
                  <span className="t">{st.name}</span>
                  {st.text && <span className="s">{st.text}</span>}
                </span>
              </label>
            </li>
          ))}
        </ul>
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
        <button className="primary" type="submit" disabled={dep.isPending}><Icon name="plus" />Deposit</button>
      </form>
      {dep.isError && <p className="error" role="alert">{dep.error.message}</p>}
      {dep.isSuccess && <p className="muted">Deposited.</p>}
      <form className="row" onSubmit={(e) => { e.preventDefault(); if (cAmt) conv.mutate(); }}>
        <label>Convert <select aria-label="Direction" value={dir} onChange={(e) => setDir(e.target.value as typeof dir)}>
          <option value="CAD-USD">CAD to USD</option><option value="USD-CAD">USD to CAD</option></select></label>
        <input type="number" step="any" min="0" aria-label="Convert amount" value={cAmt} onChange={(e) => setCAmt(e.target.value)} />
        <button className="primary" type="submit" disabled={conv.isPending}><Icon name="refresh" />Convert</button>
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
          <button type="button" className="danger-link" onClick={() => setAsking(true)}><Icon name="trash" />Delete account</button>
        ) : (
          <span className="confirm">
            <p className="small">Delete <b>{name}</b>? Its cash, holdings, orders, trades and value history are removed for good.
              Signals and watchlists stay.</p>
            <button type="button" className="danger" disabled={del.isPending} onClick={() => del.mutate()}>
              <Icon name="trash" />{del.isPending ? "Deleting…" : `Delete ${name}`}</button>
            <button type="button" className="link" onClick={() => setAsking(false)}><Icon name="x" />Cancel</button>
            {del.isError && <p className="error" role="alert">{del.error.message}</p>}
          </span>
        )}
      </span>
    </DrawerActions>
  );
}

function Panel({ id, name, kind, onDeleted }: { id: number; name: string; kind: AccountKind; onDeleted: () => void }) {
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
        <button type="button" className="link" onClick={() => setCash(!cash)}><Icon name="plus" />Deposit or convert cash</button>
        {cash && <CashForms id={id} />}
      </div>
      <DeleteAccount id={id} name={name} onDone={onDeleted} />
    </div>
  );
}

function NewAccount({ onDone }: { onDone: (id: number) => void }) {
  const qc = useQueryClient();
  const [kind, setKind] = useState<AccountKind>("INVESTING");
  const [name, setName] = useState("");
  const [platform, setPlatform] = useState("");
  const [cash, setCash] = useState("");
  const [dayCad, setDayCad] = useState("25000");
  const [dayUsd, setDayUsd] = useState("25000");
  const [limits, setLimits] = useState<DayLimits>(DEFAULT_LIMITS);
  const [localError, setLocalError] = useState<string | null>(null);
  const formId = useId();
  const isDay = kind === "DAY";
  const create = useMutation({
    mutationFn: () => createAccount(isDay
      ? { name: name.trim(), kind: "DAY", ...(platform.trim() ? { platform: platform.trim() } : {}),
          starting_cash_cad: dayCad.trim(), starting_cash_usd: dayUsd.trim(), day_settings: limitsBody(limits) }
      : { name: name.trim(), ...(platform.trim() ? { platform: platform.trim() } : {}),
          ...(cash.trim() ? { starting_cash_cad: cash.trim() } : {}) }),
    onSuccess: (acct) => {
      for (const k of ["accounts", "summary"]) void qc.invalidateQueries({ queryKey: [k] });
      onDone(acct.id);
    },
  });
  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (!name.trim()) return;
    const err = !isDay ? null
      : !(Number(dayCad) > 0) || !(Number(dayUsd) > 0) ? "Starting cash must be above 0 in both currencies" : validateLimits(limits);
    setLocalError(err);
    if (!err) create.mutate();
  };
  return (
    <form id={formId} onSubmit={submit}>
      <DrawerActions>
        <button className="primary" type="submit" form={formId} disabled={!name.trim() || create.isPending}><Icon name="plus" />Create account</button>
      </DrawerActions>
      {localError && <p className="error" role="alert">{localError}</p>}
      {create.isError && <p className="error" role="alert">{create.error.message}</p>}
      <div className="seg" role="group" aria-label="Kind of account">
        <button type="button" className={!isDay ? "on" : ""} aria-pressed={!isDay} onClick={() => setKind("INVESTING")}>Investing</button>
        <button type="button" className={isDay ? "on" : ""} aria-pressed={isDay} onClick={() => setKind("DAY")}>Day trading</button>
      </div>
      <label className="fld">Name <input aria-label="Account name" value={name} onChange={(e) => setName(e.target.value)} /></label>
      <label className="fld">Platform (optional) <input aria-label="Platform" value={platform} placeholder={isDay ? "Paper" : "Wealthsimple"}
        onChange={(e) => setPlatform(e.target.value)} /></label>
      {isDay ? (
        <>
          <label className="fld">Starting cash, CAD <input aria-label="Starting cash CAD" type="number" min="0" step="any" value={dayCad}
            onChange={(e) => setDayCad(e.target.value)} /></label>
          <label className="fld">Starting cash, USD <input aria-label="Starting cash USD" type="number" min="0" step="any" value={dayUsd}
            onChange={(e) => setDayUsd(e.target.value)} /></label>
          <p className="note">Cash is kept per currency, so US stocks are bought with USD and pay no conversion fee per trade.</p>
          <DayLimitsFields value={limits} onChange={setLimits} />
        </>
      ) : (
        <>
          <label className="fld">Starting cash, CAD <input aria-label="Starting cash" type="number" min="0" step="any" value={cash}
            placeholder="Default" onChange={(e) => setCash(e.target.value)} /></label>
          <p className="note">Leave starting cash empty to use the default from Settings. You can import your real holdings after creating it.</p>
        </>
      )}
    </form>
  );
}

export default function Accounts() {
  const summary = useQuery({ queryKey: ["summary"], queryFn: getSummary });
  const [settingsFor, setSettingsFor] = useState<{ id: number; name: string; kind: AccountKind } | null>(null);
  const [creating, setCreating] = useState(false);
  return (
    <div>
      <PageHeader title="Accounts" sub="Each account has its own cash, holdings, settings and strategies.">
        <Link className="ghost phone-only" to="/settings"><Icon name="settings" />Settings</Link>
        <Link className="ghost" to="/import/wealthsimple"><Icon name="upload" />Import Wealthsimple</Link>
        <button type="button" className="primary" onClick={() => setCreating(true)}><Icon name="plus" />New account</button>
      </PageHeader>
      {summary.isPending ? <p className="muted">Loading…</p>
        : summary.isError ? <p className="error" role="alert">Could not load accounts: {summary.error.message}</p>
        : (
          <ul className="plain">
            {summary.data.map((r) => {
              const isTotal = r.account_id === null;
              const id = r.account_id;
              const value = (
                <div className="right">
                  <span className="t">{money(r.total_cad, "CAD")}</span>
                  <span className={`s ${r.change_pct != null && Number(r.change_pct) < 0 ? "dn" : ""}`}>
                    {r.change_pct != null ? pct(r.change_pct) : ""}</span>
                </div>
              );
              return (
                <li key={id ?? "total"} className="acct-row" data-testid={isTotal ? "total-row" : undefined}>
                  {isTotal ? (
                    <div className="hrow-main static"><span className="t">{r.name}</span>{value}</div>
                  ) : (
                    <>
                      <Link className="hrow-main" to={r.kind === "DAY" ? `/day/${id}` : `/a/${id}`} aria-label={`Open ${r.name}`}>
                        <span><span className="t">{r.name}</span>{r.created_by === "claude" && <ByClaude reason={r.reason} />}{r.platform && <span className="s">{r.platform}</span>}</span>
                        {value}
                      </Link>
                      <span className="row-actions">
                        {r.kind !== "DAY" && <Link className="ghost" to={`/accounts/${id}/import`} aria-label={`Import into ${r.name}`}><Icon name="upload" />Import</Link>}
                        <button type="button" className="pill o" onClick={() => setSettingsFor({ id: id!, name: r.name, kind: r.kind === "DAY" ? "DAY" : "INVESTING" })}>
                          <Icon name="settings" />Settings<span className="sr-only"> {r.name}</span>
                        </button>
                      </span>
                    </>
                  )}
                </li>
              );
            })}
          </ul>
        )}
      {creating && (
        <Drawer title="New account" onClose={() => setCreating(false)}>
          <NewAccount onDone={() => setCreating(false)} />
        </Drawer>
      )}
      {settingsFor && (
        <Drawer title={`${settingsFor.name} settings`} onClose={() => setSettingsFor(null)}>
          <Panel id={settingsFor.id} name={settingsFor.name} kind={settingsFor.kind} onDeleted={() => setSettingsFor(null)} />
        </Drawer>
      )}
    </div>
  );
}
