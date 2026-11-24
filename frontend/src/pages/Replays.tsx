import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useNavigate, useParams, useSearchParams } from "react-router-dom";
import { getReplay, getReplays, stopReplay } from "../api";
import PageHeader from "../components/PageHeader";
import ReplayForm from "../components/replays/ReplayForm";
import ReplayRun from "../components/replays/ReplayRun";
import ReplayList, { sortRows } from "../components/replays/ReplayList";
import ReplayCompare from "../components/replays/ReplayCompare";
import { tick as tickRow } from "../components/replays/compare";
import { BUSY } from "../components/replays/replayText";

type Tab = "ALL" | "INVESTING" | "DAY";
const TABS: { key: Tab; label: string }[] = [
  { key: "ALL", label: "All" }, { key: "INVESTING", label: "Investing" }, { key: "DAY", label: "Day trading" },
];
const onPhone = () => typeof window.matchMedia === "function" && window.matchMedia("(max-width: 699.98px)").matches;

export default function Replays() {
  const { replayId } = useParams();
  const openId = replayId ? Number(replayId) : null;
  const [search, setSearch] = useSearchParams();
  const isNew = search.get("new") === "1";
  const navigate = useNavigate();
  const qc = useQueryClient();
  const [ticked, setTicked] = useState<number[]>([]);
  const [tab, setTab] = useState<Tab>("ALL");
  const [note, setNote] = useState<string | null>(null);

  const list = useQuery({
    queryKey: ["replays", "all"],
    queryFn: () => getReplays(),
    refetchInterval: (q) => ((q.state.data ?? []).some((r) => BUSY.has(r.status)) ? 2000 : false),
  });
  const strategyParam = Number(search.get("strategy")) || null;
  const againId = Number(search.get("again")) || null;
  const againQ = useQuery({ queryKey: ["replays", "one", againId], queryFn: () => getReplay(againId!), enabled: isNew && againId != null });
  const stop = useMutation({ mutationFn: stopReplay, onSuccess: () => qc.invalidateQueries({ queryKey: ["replays"] }) });

  const rows = list.data ?? [];
  const shown = tab === "ALL" ? rows : rows.filter((r) => r.kind === tab);

  // With nothing open, ticked or being created, open the newest finished replay.
  const newestDone = sortRows(rows).find((r) => r.status === "DONE");
  useEffect(() => {
    if (openId == null && ticked.length === 0 && !isNew && newestDone && !onPhone()) {
      navigate(`/replays/${newestDone.id}`, { replace: true });
    }
  }, [openId, ticked.length, isNew, newestDone, navigate]);

  const open = (id: number) => { setTicked([]); setNote(null); navigate(`/replays/${id}`); };
  const tick = (id: number) => {
    if (isNew) setSearch({});
    const row = rows.find((r) => r.id === id);
    if (!row) return;
    const next = tickRow(ticked, row, rows);
    setTicked(next.ticked);
    setNote(next.note);
  };
  const changeTab = (t: Tab) => { setTab(t); setTicked([]); setNote(null); };
  const hasPane = openId != null || ticked.length > 0 || isNew;
  const newReplay = () => { setTicked([]); setNote(null); setSearch({ new: "1" }); };

  let pane;
  if (isNew && againId != null && againQ.isPending) pane = <p className="muted">Loading…</p>;
  else if (isNew) pane = <ReplayForm key={`${strategyParam}-${againId}`} strategyId={strategyParam} again={againQ.data ?? null}
    onStarted={(r) => navigate(`/replays/${r.id}`)} onCancel={() => navigate("/replays")} />;
  else if (ticked.length > 1) pane = <ReplayCompare ids={ticked} onClear={() => { setTicked([]); setNote(null); }} />;
  else if (ticked.length === 1) pane = <p className="muted">Tick another replay to compare.</p>;
  else if (openId != null) pane = <ReplayRun key={openId} id={openId} onDeleted={() => navigate("/replays")}
    onRunAgain={(r) => navigate(`/replays?new=1&strategy=${r.strategy_id}&again=${r.id}`)} />;
  else pane = <p className="muted">Pick a replay from the list.</p>;

  return (
    <>
      <PageHeader title="Replays" sub="Run a strategy over past prices and see how it would have done against buy-and-hold. Results are estimates.">
        <button type="button" className="primary" onClick={newReplay}>+ New replay</button>
      </PageHeader>
      {list.isPending ? <p className="muted">Loading…</p>
        : list.isError ? <p className="error" role="alert">Could not load replays: {list.error.message}</p>
        : rows.length === 0 && !isNew ? (
          <div className="rp-empty">
            <p className="muted">No replays yet.</p>
            <button type="button" className="primary" onClick={newReplay}>+ New replay</button>
          </div>
        ) : (
          <>
            <div className="tabs" role="group" aria-label="Kind of replay">
              {TABS.map((t) => (
                <button key={t.key} type="button" aria-pressed={tab === t.key} className={tab === t.key ? "on" : undefined}
                  onClick={() => changeTab(t.key)}>{t.label}</button>
              ))}
            </div>
            <div className={`rp-cols${hasPane ? " has-pane" : ""}`}>
              <div className="rp-list">
                <p className="small muted rp-count">{shown.length} {shown.length === 1 ? "replay" : "replays"} · tick two or more to compare</p>
                {note && <p className="small warn" role="status">{note}</p>}
                <ReplayList rows={shown} openId={isNew ? null : openId} ticked={ticked} onOpen={open} onTick={tick}
                  onStop={(id) => stop.mutate(id)} stopping={stop.isPending} />
              </div>
              <div className="rp-pane">
                <Link to="/replays" className="rp-back link" onClick={() => { setTicked([]); setNote(null); }}>← All replays</Link>
                {pane}
              </div>
            </div>
          </>
        )}
    </>
  );
}
