import { useQuery } from "@tanstack/react-query";
import { getDayStrategies, type ReplayRow, type StrategyDef } from "../../api";
import { describeDayStrategy } from "../../dayStrategyText";
import { describeStrategy } from "../../strategyText";
import { duration, measureRows, settingRows, utcMs } from "./replayText";

/** The replay's rules as one text ("—" when unknown); a day strategy's come from the strategies list. */
export function useRulesText(r: ReplayRow): string {
  const dayActive = useQuery({ queryKey: ["strategies", "day", "active"], queryFn: () => getDayStrategies(false), enabled: r.kind === "DAY" });
  const dayArchived = useQuery({ queryKey: ["strategies", "day", "archived"], queryFn: () => getDayStrategies(true), enabled: r.kind === "DAY" });
  if (r.kind === "INVESTING") return r.rules ? describeStrategy(r.rules as unknown as StrategyDef) : "—";
  const s = [...(dayActive.data ?? []), ...(dayArchived.data ?? [])].find((d) => d.id === r.strategy_id);
  return s ? describeDayStrategy(s.definition) : "—";
}

const HEADLINE = new Set(["Return", "Largest drop", "Win rate"]);

/** Measures (once the replay has a result), Settings and Rules as lists: the "Settings used" tab. Return, largest drop and win rate are in the headline, Stocks in the subtitle. */
export function RunLists({ replay: r, hasResult }: { replay: ReplayRow; hasResult: boolean }) {
  const rules = useRulesText(r);
  const measures = measureRows(r).filter(([k]) => !HEADLINE.has(k));
  const settings = settingRows(r).filter(([k]) => k !== "Stocks");
  if (r.started_at && r.finished_at) settings.push(["Took", duration(utcMs(r.finished_at) - utcMs(r.started_at))]);
  const lines = (k: string, v: string) => (k === "Starting cash" ? v.split(" + ").map((l) => <span key={l} style={{ display: "block" }}>{l}</span>) : v);
  return (
    <div className="run-lists">
      {hasResult && (
        <div>
          <h3>Measures</h3>
          <dl className="run-dl">{measures.map(([k, v]) => <div key={k}><dt>{k}</dt><dd>{v}</dd></div>)}</dl>
        </div>
      )}
      <div>
        <h3>Settings</h3>
        <dl className="run-dl">{settings.map(([k, v]) => <div key={k}><dt>{k}</dt><dd>{lines(k, v)}</dd></div>)}</dl>
      </div>
      <div>
        <h3>Rules</h3>
        <div className="small">{rules.split(" · ").map((l) => <p key={l} style={{ margin: "0 0 4px" }}>{l}</p>)}</div>
      </div>
    </div>
  );
}
