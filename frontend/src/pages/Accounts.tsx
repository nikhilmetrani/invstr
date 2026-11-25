import { useId, useState, type FormEvent } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { createAccount, getSummary, type AccountKind } from "../api";
import { money, pct } from "../format";
import AccountPanel from "../components/AccountPanel";
import ByClaude from "../components/ByClaude";
import DayLimitsFields, { DEFAULT_LIMITS, limitsBody, validateLimits, type DayLimits } from "../components/DayLimitsFields";
import Drawer, { DrawerActions } from "../components/Drawer";
import Icon from "../components/Icon";
import PageHeader from "../components/PageHeader";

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
          <AccountPanel id={settingsFor.id} name={settingsFor.name} kind={settingsFor.kind} onDeleted={() => setSettingsFor(null)} />
        </Drawer>
      )}
    </div>
  );
}
