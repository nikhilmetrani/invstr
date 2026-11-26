import { useId, useState, type FormEvent } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useNavigate } from "react-router-dom";
import { createAccount, getSummary, getWatchlists, type AccountKind, type SummaryRow, type Watchlist } from "../api";
import { setupLine } from "../accountSetup";
import { cadWhole } from "../format";
import AccountPanel from "../components/AccountPanel";
import ByClaude from "../components/ByClaude";
import DayLimitsFields, { DEFAULT_LIMITS, limitsBody, validateLimits, type DayLimits } from "../components/DayLimitsFields";
import Drawer, { DrawerActions } from "../components/Drawer";
import Icon from "../components/Icon";
import PageHeader from "../components/PageHeader";
import { Button, Empty, OverflowMenu, Row, SectionHead, Tag } from "../components/ui";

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

type SettingsTarget = { id: number; name: string; kind: AccountKind };

function AccountRow({ r, lists, onSettings }: { r: SummaryRow; lists: Watchlist[]; onSettings: (t: SettingsTarget) => void }) {
  const nav = useNavigate();
  const id = r.account_id!;
  const isDay = r.kind === "DAY";
  const target: SettingsTarget = { id, name: r.name, kind: isDay ? "DAY" : "INVESTING" };
  const names = lists.filter((l) => r.setup?.watchlist_ids.includes(l.id)).map((l) => l.name);
  const meta = r.setup
    ? setupLine(r.setup, names).map((m) =>
      m === "auto trading on" ? <span key={m} className="up">{m}</span> : m)
    : undefined;
  return (
    <Row
      title={<>{r.name}{r.platform && <> <Tag>{r.platform}</Tag></>}{r.created_by === "claude" && <ByClaude reason={r.reason} />}</>}
      meta={meta}
      num={cadWhole(Math.round(Number(r.total_cad)))} sub="value"
      onOpen={() => nav(`/a/${id}`)} openLabel={`Open ${r.name}`}
      actions={(
        <>
          <Button size="sm" onClick={() => onSettings(target)}>Settings<span className="sr-only"> {r.name}</span></Button>
          <OverflowMenu label={`More for ${r.name}`} items={[
            ...(isDay ? [] : [{ label: "Import", icon: "upload" as const, onSelect: () => nav(`/accounts/${id}/import`) }]),
            ...(isDay ? [] : ["sep" as const]),
            { label: "Delete…", icon: "trash" as const, danger: true, onSelect: () => onSettings(target) },
          ]} />
        </>
      )}
    />
  );
}

export default function Accounts() {
  const summary = useQuery({ queryKey: ["summary"], queryFn: getSummary });
  const watchlists = useQuery({ queryKey: ["watchlists"], queryFn: getWatchlists });
  const [settingsFor, setSettingsFor] = useState<SettingsTarget | null>(null);
  const [creating, setCreating] = useState(false);
  const accounts = summary.data?.filter((r) => r.account_id !== null) ?? [];
  const groups = [
    { title: "Investing", rows: accounts.filter((r) => r.kind !== "DAY") },
    { title: "Day trading", rows: accounts.filter((r) => r.kind === "DAY") },
  ];
  return (
    <div>
      <PageHeader title="Accounts" sub="Each account has its own cash, holdings, settings and strategies.">
        <Link className="btn btn-secondary" to="/import/wealthsimple"><Icon name="upload" />Import from Wealthsimple</Link>
        <Button kind="primary" icon="plus" onClick={() => setCreating(true)}>New account</Button>
      </PageHeader>
      {summary.isPending ? <p className="muted">Loading…</p>
        : summary.isError ? <p className="error" role="alert">Could not load accounts: {summary.error.message}</p>
        : accounts.length === 0 ? <Empty title="No accounts yet" />
        : groups.filter((g) => g.rows.length > 0).map((g) => (
          <div className="sec" key={g.title}>
            <SectionHead title={g.title} count={g.rows.length} />
            {g.rows.map((r) => <AccountRow key={r.account_id} r={r} lists={watchlists.data ?? []} onSettings={setSettingsFor} />)}
          </div>
        ))}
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
