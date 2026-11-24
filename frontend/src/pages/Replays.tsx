import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useNavigate, useParams, useSearchParams } from "react-router-dom";
import { ApiError, getReplay, getReplays, stopReplay } from "../api";
import PageHeader from "../components/PageHeader";
import ReplayList, { sortRows } from "../components/replays/ReplayList";
import { BUSY } from "../components/replays/replayText";

type Tab = "ALL" | "INVESTING" | "DAY";
const TABS: { key: Tab; label: string }[] = [
  { key: "ALL", label: "All" }, { key: "INVESTING", label: "Investing" }, { key: "DAY", label: "Day trading" },
];
const MAX_COMPARE = 6;
const onPhone = () => typeof window.matchMedia === "function" && window.matchMedia("(max-width: 699.98px)").matches;

/** Until the detail pane (Task 5) lands. */
function OpenReplay({ id }: { id: number }) {
  const q = useQuery({ queryKey: ["replays", "one", id], queryFn: () => getReplay(id), retry: false });
  if (q.isPending) return <p className="muted">Loading…</p>;
  if (q.isError) {
    return q.error instanceof ApiError && q.error.status === 404
      ? <p className="muted">This replay no longer exists.</p>
      : <p className="error" role="alert">Could not load the replay: {q.error.message}</p>;
  }
  return <p className="muted">Replay {q.data.id}</p>;
}

export default function Replays() {
  const { replayId } = useParams();
  const openId = replayId ? Number(replayId) : null;
  const [search, setSearch] = useSearchParams();
  const isNew = search.get("new") === "1";
  const navigate = useNavigate();
  const qc = useQueryClient();
  const [ticked, setTicked] = useState<number[]>([]);
  const [tab, setTab] = useState<Tab>("ALL");

  const list = useQuery({
    queryKey: ["replays", "all"],
    queryFn: () => getReplays(),
    refetchInterval: (q) => ((q.state.data ?? []).some((r) => BUSY.has(r.status)) ? 2000 : false),
  });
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

  const open = (id: number) => { setTicked([]); navigate(`/replays/${id}`); };
  const tick = (id: number) =>
    setTicked((t) => (t.includes(id) ? t.filter((x) => x !== id) : t.length < MAX_COMPARE ? [...t, id] : t));
  const hasPane = openId != null || ticked.length > 0 || isNew;
  const newReplay = () => { setTicked([]); setSearch({ new: "1" }); };

  let pane;
  if (isNew) pane = <p className="muted">New replay</p>;
  else if (ticked.length > 0) pane = <p className="muted">Comparing {ticked.length} replays</p>;
  else if (openId != null) pane = <OpenReplay id={openId} />;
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
                  onClick={() => setTab(t.key)}>{t.label}</button>
              ))}
            </div>
            <div className={`rp-cols${hasPane ? " has-pane" : ""}`}>
              <div className="rp-list">
                <p className="small muted rp-count">{shown.length} {shown.length === 1 ? "replay" : "replays"} · tick two or more to compare</p>
                <ReplayList rows={shown} openId={openId} ticked={ticked} onOpen={open} onTick={tick}
                  onStop={(id) => stop.mutate(id)} stopping={stop.isPending} />
              </div>
              <div className="rp-pane">
                <Link to="/replays" className="rp-back link" onClick={() => setTicked([])}>← All replays</Link>
                {pane}
              </div>
            </div>
          </>
        )}
    </>
  );
}
