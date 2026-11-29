import { useEffect, useMemo, useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useLocation, useNavigate, useParams } from "react-router-dom";
import {
  getAccountSettings, getAccounts, getDashboard, getDayScans, getDaySettings, getDayStrategies, getStrategiesFull,
  getWatchlists, patchAccount, patchDaySettings, type AccountKind, type AccountSettings, type DaySettings,
} from "../api";
import { DEFAULT_LIMITS, limitsBody, limitsFrom, validateLimits, type DayLimits } from "../components/DayLimitsFields";
import Icon from "../components/Icon";
import PageHeader from "../components/PageHeader";
import { pickedToday } from "../components/StocksSetting";
import CashSection from "../components/settings/CashSection";
import DayLimitsSection from "../components/settings/DayLimitsSection";
import DeleteSection from "../components/settings/DeleteSection";
import FeesSection from "../components/settings/FeesSection";
import GeneralSection from "../components/settings/GeneralSection";
import LeaveDialog from "../components/settings/LeaveDialog";
import SaveBar from "../components/settings/SaveBar";
import SettingsNav from "../components/settings/SettingsNav";
import ShortingSection from "../components/settings/ShortingSection";
import SizingSection from "../components/settings/SizingSection";
import StocksSection from "../components/settings/StocksSection";
import StrategiesSection, { type StrategyRow } from "../components/settings/StrategiesSection";
import {
  FIELD_SECTION, SECTION_TITLES, changedSections, fieldErrors, navValue, sectionsFor,
  type FieldErrors, type Form, type SectionId,
} from "../components/settings/settingsForm";
import { describeDayStrategy } from "../dayStrategyText";
import { useLeaveGuard } from "../useLeaveGuard";
import { describeStrategy } from "../strategyText";

const INVALIDATE = ["accounts", "summary", "account-settings", "compare", "strategies", "dashboard", "day-settings", "day-live"];

const scrollTo = (id: string) => document.getElementById(id)?.scrollIntoView?.({ behavior: "smooth", block: "start" });

/** `/a/:accountId/settings`: keyed by account so switching accounts starts from that account's values. */
export default function AccountSettingsRoute() {
  const { accountId } = useParams();
  return <AccountSettingsPage key={accountId} id={Number(accountId)} />;
}

function AccountSettingsPage({ id }: { id: number }) {
  const accounts = useQuery({ queryKey: ["accounts"], queryFn: getAccounts });
  const row = accounts.data?.find((a) => a.id === id);
  const kind: AccountKind | undefined = row ? (row.kind ?? "INVESTING") : undefined;
  const isDay = kind === "DAY";
  const settings = useQuery({ queryKey: ["account-settings", id], queryFn: () => getAccountSettings(id) });
  const daySettings = useQuery({ queryKey: ["day-settings", id], queryFn: () => getDaySettings(id), enabled: isDay });
  const strategies = useQuery({
    queryKey: ["strategies", isDay ? "day" : "investing-active", "settings-rows"],
    enabled: kind !== undefined,
    queryFn: async (): Promise<StrategyRow[]> => isDay
      ? (await getDayStrategies(false)).map((r) => ({
        id: r.id, name: r.name, text: r.rules_text ?? describeDayStrategy(r.definition), direction: r.definition.direction ?? "LONG",
      }))
      : (await getStrategiesFull(false)).map((r) => ({
        id: r.id, name: r.name, text: r.definition ? describeStrategy(r.definition) : "", direction: r.definition?.direction ?? "LONG",
      })),
  });

  const err = accounts.error ?? settings.error ?? (isDay ? daySettings.error : null) ?? strategies.error;
  if (err) return <p className="error" role="alert">Could not load the settings: {err.message}</p>;
  if (accounts.isSuccess && !row) return <p className="error" role="alert">There is no account {id}.</p>;
  if (!kind || !settings.data || !strategies.data || (isDay && !daySettings.data)) return <p className="muted">Loading…</p>;
  return <SettingsForm id={id} kind={kind} s={settings.data} day={daySettings.data} strategies={strategies.data} />;
}

function SettingsForm({ id, kind, s, day, strategies }: {
  id: number; kind: AccountKind; s: AccountSettings; day?: DaySettings; strategies: StrategyRow[];
}) {
  const qc = useQueryClient();
  const navigate = useNavigate();
  const location = useLocation();
  const isDay = kind === "DAY";
  const sections = useMemo(() => sectionsFor(kind), [kind]);

  const [base, setBase] = useState<Form>(s);
  const [f, setF] = useState<Form>(s);
  const [baseLimits, setBaseLimits] = useState<DayLimits | null>(isDay ? (day ? limitsFrom(day) : DEFAULT_LIMITS) : null);
  const [limits, setLimits] = useState<DayLimits | null>(baseLimits);
  const [checked, setChecked] = useState(false);
  const [saved, setSaved] = useState(false);
  const [deleted, setDeleted] = useState(false);
  const [current, setCurrent] = useState<SectionId>(sections[0]);

  const dashboard = useQuery({ queryKey: ["dashboard", id], queryFn: () => getDashboard(id) });
  const lists = useQuery({ queryKey: ["watchlists"], queryFn: getWatchlists });
  const scans = useQuery({ queryKey: ["day-scans"], queryFn: getDayScans, enabled: f.scan_on, retry: false });
  const totalCad = dashboard.data ? Number(dashboard.data.account.total_cad) : undefined;

  const changed = changedSections(base, f, baseLimits, limits);
  const changedTitles = changed.map((c) => SECTION_TITLES[c]);
  const guard = useLeaveGuard(changed.length > 0 && !deleted);

  // Errors of the fields this kind shows; checked only once Save was tried.
  const allErrors = useMemo(() => {
    const e = fieldErrors(f);
    const shown = new Set(sections);
    return Object.fromEntries(Object.entries(e).filter(([k]) => shown.has(FIELD_SECTION[k as keyof Form]))) as FieldErrors;
  }, [f, sections]);
  const limitsError = isDay && limits ? validateLimits(limits) : null;
  const errors = checked ? allErrors : {};

  const save = useMutation({
    mutationFn: async (v: { f: Form; limits: DayLimits | null }) => {
      await patchAccount(id, v.f);
      if (isDay && v.limits) await patchDaySettings(id, limitsBody(v.limits));
      return v;
    },
    onSuccess: (v) => {
      setBase(v.f);
      setBaseLimits(v.limits);
      setChecked(false);
      setSaved(true);
      for (const k of INVALIDATE) qc.invalidateQueries({ queryKey: [k] });
    },
  });

  useEffect(() => {
    if (!saved) return;
    const t = setTimeout(() => setSaved(false), 4000);
    return () => clearTimeout(t);
  }, [saved]);
  // A new edit replaces "Saved." with the bar.
  useEffect(() => { if (changed.length > 0) setSaved(false); }, [changed.length]);

  /** Validates and saves; false when a field is broken (scrolled to) or the save failed. */
  const trySave = async (): Promise<boolean> => {
    setChecked(true);
    const bad = new Set((Object.keys(allErrors) as (keyof Form)[]).map((k) => FIELD_SECTION[k]));
    if (limitsError) bad.add("limits");
    const first = sections.find((x) => bad.has(x));
    if (first) { scrollTo(first); return false; }
    try { await save.mutateAsync({ f, limits }); return true; } catch { return false; }
  };
  const discard = () => { setF(base); setLimits(baseLimits); setChecked(false); save.reset(); };

  useEffect(() => { if (deleted) navigate("/"); }, [deleted, navigate]);

  // Opening with a hash (or following a link to one) scrolls to that card and flashes it; the section list's own clicks don't flash.
  const quiet = useRef(false);
  useEffect(() => {
    if (quiet.current) { quiet.current = false; return; }
    const el = location.hash ? document.getElementById(location.hash.slice(1)) : null;
    if (!el || !el.classList.contains("set-sec")) return;
    el.scrollIntoView?.({ behavior: "smooth", block: "start" });
    el.classList.add("flash");
    const t = setTimeout(() => el.classList.remove("flash"), 2000);
    return () => { clearTimeout(t); el.classList.remove("flash"); };
  }, [location.hash]);

  // A click on the list owns the mark while the page scrolls there (the last cards can't reach the top).
  const spyPause = useRef(0);
  const go = (sid: SectionId) => {
    spyPause.current = Date.now() + 1000;
    if (location.hash !== `#${sid}`) quiet.current = true;
    setCurrent(sid);
    navigate({ hash: `#${sid}` }, { replace: true });
    scrollTo(sid);
  };

  // Scroll-spy: the topmost card in the upper part of the view is the current one.
  useEffect(() => {
    if (typeof IntersectionObserver === "undefined") return;
    const seen = new Map<string, boolean>();
    const io = new IntersectionObserver((entries) => {
      for (const e of entries) seen.set(e.target.id, e.isIntersecting);
      const top = sections.find((x) => seen.get(x));
      if (top && Date.now() > spyPause.current) setCurrent(top);
    }, { rootMargin: "-80px 0px -60% 0px" });
    for (const x of sections) { const el = document.getElementById(x); if (el) io.observe(el); }
    return () => io.disconnect();
  }, [sections]);

  const listedStrategies = strategies.filter((r) => f.strategy_ids.includes(r.id)).length;
  const values = Object.fromEntries(sections.map((x) => [x, navValue(x, f, {
    limits: limits ?? undefined, listedStrategies, cadCash: dashboard.data?.account.cad_cash,
  })])) as Partial<Record<SectionId, string>>;
  const dirty = (x: SectionId) => changed.includes(x);
  const p = { f, set: setF, errors };

  return (
    <div className="set-page">
      <Link className="set-back" to={`/a/${id}`}>‹ {base.name}</Link>
      <PageHeader title="Account settings"
        sub={[isDay ? "Day-trading account" : "Investing account", base.platform].filter(Boolean).join(" · ")}>
        {!isDay && <Link className="btn btn-secondary" to={`/accounts/${id}/import`}><Icon name="upload" />Import holdings</Link>}
      </PageHeader>
      <div className="set-grid">
        <SettingsNav sections={sections} values={values} dirty={changed} current={current} onGo={go} />
        <div className="set-cards">
          <GeneralSection {...p} dirty={dirty("general")} />
          {lists.data ? (
            <StocksSection {...p} lists={lists.data} dirty={dirty("stocks")}
              todayPicks={scans.data ? pickedToday(f, scans.data) : undefined} />
          ) : (
            <section id="stocks" className="set-sec">
              {lists.isError ? <p className="error" role="alert">Could not load watchlists: {lists.error.message}</p>
                : <p className="muted">Loading stocks…</p>}
            </section>
          )}
          <StrategiesSection {...p} kind={kind} strategies={strategies} dirty={dirty("strategies")} />
          {isDay && limits ? (
            <DayLimitsSection limits={limits} setLimits={setLimits} error={checked ? limitsError : null}
              totalCad={totalCad} dirty={dirty("limits")} />
          ) : <SizingSection {...p} totalCad={totalCad} dirty={dirty("sizing")} />}
          <FeesSection {...p} dirty={dirty("fees")} />
          <ShortingSection {...p} day={isDay} dirty={dirty("shorting")} />
          <CashSection id={id} account={dashboard.data?.account} />
          <DeleteSection id={id} name={base.name} onDeleted={() => setDeleted(true)} />
          <SaveBar changed={changedTitles} saving={save.isPending} saved={saved}
            error={save.isError ? save.error.message : null} onDiscard={discard} onSave={() => { void trySave(); }} />
        </div>
      </div>
      {guard.blocked && (
        <LeaveDialog name={base.name} changed={changedTitles} saving={save.isPending}
          onStay={guard.stay} onLeave={guard.leave}
          onSaveLeave={async () => { if (await trySave()) guard.leave(); else guard.stay(); }} />
      )}
    </div>
  );
}
