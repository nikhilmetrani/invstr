import { useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useNavigate } from "react-router-dom";
import {
  createAccount, getAccountSettings, getAccounts, getDaySettings, getWatchlists, patchAccount,
  type AccountKind, type AccountSummary, type NewAccountBody,
} from "../api";
import { getLastAccount } from "../account";
import { limitsBody, limitsFrom, validateLimits, type DayLimits } from "../components/DayLimitsFields";
import Icon from "../components/Icon";
import PageHeader from "../components/PageHeader";
import SinglePick from "../components/SinglePick";
import CopyGroups from "../components/settings/CopyGroups";
import DayLimitsSection from "../components/settings/DayLimitsSection";
import FeesSection from "../components/settings/FeesSection";
import KindCards from "../components/settings/KindCards";
import { Field, SettingsSection } from "../components/settings/Section";
import ShortingSection from "../components/settings/ShortingSection";
import SizingSection from "../components/settings/SizingSection";
import StocksSection from "../components/settings/StocksSection";
import StrategiesSection from "../components/settings/StrategiesSection";
import {
  FIELD_SECTION, SECTION_TITLES, changedSections, fieldErrors, navValue, sectionsFor,
  type FieldErrors, type Form, type SectionId,
} from "../components/settings/settingsForm";
import { useStrategyRows } from "../components/settings/useStrategyRows";
import { Button } from "../components/ui";

const INVALIDATE = ["accounts", "summary", "overview"];
const NOT_COPIED: SectionId[] = ["general", "cash", "delete"];
const kindOf = (a: AccountSummary): AccountKind => a.kind ?? "INVESTING";

/** `/accounts/new`: the essentials, plus everything else copied from an account of the same kind. */
export default function NewAccount() {
  const accounts = useQuery({ queryKey: ["accounts"], queryFn: getAccounts });
  if (accounts.isPending) return <p className="muted">Loading…</p>;
  if (accounts.isError) return <p className="error" role="alert">Could not load accounts: {accounts.error.message}</p>;
  return <NewAccountForm accounts={accounts.data} />;
}

function NewAccountForm({ accounts }: { accounts: AccountSummary[] }) {
  const qc = useQueryClient();
  const navigate = useNavigate();
  const firstRun = accounts.length === 0;
  const ofKind = (k: AccountKind) => accounts.filter((a) => kindOf(a) === k);
  const defaultSource = (k: AccountKind): number | null => {
    const list = ofKind(k);
    const last = getLastAccount();
    return (list.find((a) => a.id === last) ?? list[0])?.id ?? null;
  };

  const [kind, setKind] = useState<AccountKind>("INVESTING");
  const isDay = kind === "DAY";
  const [name, setName] = useState("");
  const [platform, setPlatform] = useState("");
  const [cash, setCash] = useState("");
  const [dayCad, setDayCad] = useState("25000");
  const [dayUsd, setDayUsd] = useState("25000");
  const [sourceId, setSourceId] = useState<number | null>(() => defaultSource("INVESTING"));
  // Edits to the copied settings; null (the whole edit or either part) means "as the source has them".
  const [edit, setEdit] = useState<{ f: Form | null; limits: DayLimits | null } | null>(null);
  const [open, setOpen] = useState<Set<SectionId>>(new Set());
  const [checked, setChecked] = useState(false);

  const settings = useQuery({
    queryKey: ["account-settings", sourceId], queryFn: () => getAccountSettings(sourceId!), enabled: sourceId !== null,
  });
  const daySettings = useQuery({
    queryKey: ["day-settings", sourceId], queryFn: () => getDaySettings(sourceId!), enabled: isDay && sourceId !== null,
  });
  const strategies = useStrategyRows(sourceId !== null ? kind : undefined);
  const lists = useQuery({ queryKey: ["watchlists"], queryFn: getWatchlists, enabled: sourceId !== null });

  const base: Form | null = sourceId !== null && settings.data ? settings.data : null;
  const baseLimits: DayLimits | null = isDay && daySettings.data ? limitsFrom(daySettings.data) : null;
  const ready = base !== null && (!isDay || baseLimits !== null);
  const f = edit?.f ?? base;
  const limits = edit?.limits ?? baseLimits;
  const setF = (nf: Form) => setEdit((e) => ({ f: nf, limits: e?.limits ?? null }));
  const setLimits = (nl: DayLimits) => setEdit((e) => ({ f: e?.f ?? null, limits: nl }));

  // A chosen source must load before Create, or the account would silently start from the defaults.
  const waiting = sourceId !== null && !ready;
  const sections = useMemo(() => sectionsFor(kind).filter((x) => !NOT_COPIED.includes(x)), [kind]);
  const changed = ready && f ? changedSections(base, f, baseLimits, limits) : [];
  const sourceName = accounts.find((a) => a.id === sourceId)?.name ?? "";

  const reset = (src: number | null) => {
    setSourceId(src);
    setEdit(null);
    setOpen(new Set());
  };
  const changeKind = (k: AccountKind) => {
    if (k === kind) return;
    setKind(k);
    reset(defaultSource(k));
  };

  // Errors: the basics, and the copied groups' fields (only once Create was tried).
  const basicsErrors: { name?: string; cash?: string } = {};
  if (!name.trim()) basicsErrors.name = "Name is required";
  if (isDay && !(Number(dayCad) > 0 && Number(dayUsd) > 0)) basicsErrors.cash = "Starting cash must be above 0 in both currencies";
  const copyErrors = useMemo(() => {
    if (!ready || !f) return {} as FieldErrors;
    const shown = new Set(sections);
    return Object.fromEntries(Object.entries(fieldErrors(f)).filter(([k]) => shown.has(FIELD_SECTION[k as keyof Form]))) as FieldErrors;
  }, [ready, f, sections]);
  const limitsError = ready && isDay && limits ? validateLimits(limits) : null;
  const shownBasics = checked ? basicsErrors : {};
  const errors = checked ? copyErrors : {};

  const create = useMutation({
    mutationFn: async (): Promise<{ id: number; patchError?: string }> => {
      const p = platform.trim() ? { platform: platform.trim() } : {};
      const body: NewAccountBody = isDay
        ? { name: name.trim(), ...p, kind: "DAY", starting_cash_cad: dayCad.trim(), starting_cash_usd: dayUsd.trim(),
            ...(ready && limits ? { day_settings: limitsBody(limits) } : {}) }
        : { name: name.trim(), ...p, ...(cash.trim() ? { starting_cash_cad: cash.trim() } : {}) };
      const acct = await createAccount(body);
      if (ready && f) {
        const { name: _n, platform: _p, ...copied } = f;
        try { await patchAccount(acct.id, copied); } catch (e) { return { id: acct.id, patchError: (e as Error).message }; }
      }
      return { id: acct.id };
    },
    onSuccess: (r) => {
      for (const k of INVALIDATE) void qc.invalidateQueries({ queryKey: [k] });
      if (!r.patchError) navigate(`/a/${r.id}`);
    },
  });

  const submit = () => {
    if (waiting) return;
    setChecked(true);
    const bad = new Set<SectionId>((Object.keys(copyErrors) as (keyof Form)[]).map((k) => FIELD_SECTION[k]));
    if (limitsError) bad.add("limits");
    if (bad.size) setOpen((o) => new Set([...o, ...bad]));
    const first = Object.keys(basicsErrors).length ? "basics" : sections.find((x) => bad.has(x));
    if (first) { document.getElementById(first)?.scrollIntoView?.({ behavior: "smooth", block: "start" }); return; }
    create.mutate();
  };

  const listed = f && strategies.data ? strategies.data.filter((r) => f.strategy_ids.includes(r.id)).length : (f?.strategy_ids.length ?? 0);
  const values = f ? Object.fromEntries(sections.map((x) => [x, navValue(x, f, { limits: limits ?? undefined, listedStrategies: listed })])) : {};
  const totalCad = !isDay && Number(cash) > 0 ? Number(cash) : undefined;

  const card = (id: SectionId) => {
    if (!f) return null;
    const p = { f, set: setF, errors, dirty: changed.includes(id) };
    switch (id) {
      case "stocks": return <StocksSection {...p} lists={lists.data} listsError={lists.isError ? lists.error.message : undefined} />;
      case "strategies": return <StrategiesSection {...p} kind={kind} strategies={strategies.data ?? []} />;
      case "sizing": return <SizingSection {...p} totalCad={totalCad} />;
      case "limits": return limits
        ? <DayLimitsSection limits={limits} setLimits={setLimits} error={checked ? limitsError : null} dirty={p.dirty} /> : null;
      case "fees": return <FeesSection {...p} />;
      case "shorting": return <ShortingSection {...p} day={isDay} />;
      default: return null;
    }
  };

  const created = create.data;
  const sourceOptions = ofKind(kind).map((a) => ({ value: a.id, label: a.name, ...(a.platform ? { detail: a.platform } : {}) }));

  return (
    <div className="set-page na-page">
      {!firstRun && <Link className="set-back" to="/all">‹ All accounts</Link>}
      <PageHeader title="New account" sub="Paper money only. You can change everything later in its settings." />
      {firstRun && (
        <div className="na-welcome">
          <h3>Welcome to invstr</h3>
          <p>Start with a paper account. It trades with pretend money on real prices, and nothing is ever sent to a broker.</p>
        </div>
      )}
      <KindCards value={kind} onChange={changeKind} />
      <SettingsSection id="basics" title="The basics">
        <Field label="Name" error={shownBasics.name}>
          {(a) => <input {...a} type="text" className="txt" value={name} onChange={(e) => setName(e.target.value)} />}
        </Field>
        <Field label="Platform" help="Optional">
          {(a) => <input {...a} type="text" className="txt" value={platform} placeholder={isDay ? "Paper" : "Wealthsimple"}
            onChange={(e) => setPlatform(e.target.value)} />}
        </Field>
        {isDay ? (
          <>
            <Field label="Starting cash, CAD" unit="CAD">
              {(a) => <input {...a} type="number" min="0" step="any" value={dayCad} aria-invalid={!!shownBasics.cash && !(Number(dayCad) > 0)}
                onChange={(e) => setDayCad(e.target.value)} />}
            </Field>
            <Field label="Starting cash, USD" unit="USD" help="US stocks trade in USD with no conversion fee per trade." error={shownBasics.cash}>
              {(a) => <input {...a} type="number" min="0" step="any" value={dayUsd} aria-invalid={!!shownBasics.cash && !(Number(dayUsd) > 0)}
                onChange={(e) => setDayUsd(e.target.value)} />}
            </Field>
          </>
        ) : (
          <Field label="Starting cash" unit="CAD" help="Empty for the default from Settings">
            {(a) => <input {...a} type="number" min="0" step="any" value={cash} onChange={(e) => setCash(e.target.value)} />}
          </Field>
        )}
      </SettingsSection>
      <SettingsSection id="copy" title="Everything else"
        description={sourceId === null
          ? "Starts with the defaults. Change them in the account's settings after creating it."
          : "Copied from an account you already have. Change any of it now or later."}>
        {sourceId !== null && (
          <>
            <Field label="Settings from">
              {(a) => <SinglePick id={a.id} label="Settings from" value={sourceId} options={sourceOptions} noun="accounts"
                onChange={(v) => { if (v !== sourceId) reset(v); }} />}
            </Field>
            {settings.isError ? (
              <p className="error" role="alert">Could not load its settings: {settings.error.message}{" "}
                <Button size="sm" onClick={() => { void settings.refetch(); }}>Try again</Button></p>
            ) : daySettings.isError ? (
              <p className="error" role="alert">Could not load its day limits: {daySettings.error.message}{" "}
                <Button size="sm" onClick={() => { void daySettings.refetch(); }}>Try again</Button></p>
            )
              : !ready ? <p className="muted">Loading its settings…</p>
              : <CopyGroups sections={sections} values={values} changed={changed} open={open} card={card}
                  onOpen={(id) => setOpen((o) => new Set([...o, id]))}
                  onDone={(id) => setOpen((o) => { const n = new Set(o); n.delete(id); return n; })} />}
          </>
        )}
      </SettingsSection>
      {create.isError && <p className="error" role="alert">Could not create the account: {create.error.message}</p>}
      {created?.patchError && (
        <p className="error" role="alert">
          The account was created, but its settings could not be saved: {created.patchError}{" "}
          <Link to={`/a/${created.id}/settings`}>Open its settings page</Link>
        </p>
      )}
      <div className="na-foot" role="region" aria-label="Create">
        <span className="na-foot-w">
          {changed.length > 0
            ? <><span className="chg">Changed from {sourceName}:</span> {changed.map((c) => SECTION_TITLES[c]).join(", ")}</>
            : "Opens the new account's Home when it's ready."}
        </span>
        {firstRun
          ? <Link className="btn btn-secondary" to="/import/wealthsimple"><Icon name="upload" />Import from Wealthsimple instead</Link>
          : <Link className="btn btn-quiet" to="/all">Cancel</Link>}
        <Button kind="primary" onClick={submit} disabled={waiting || create.isPending || created !== undefined}>
          {create.isPending ? "Creating…" : "Create account"}
        </Button>
      </div>
    </div>
  );
}
