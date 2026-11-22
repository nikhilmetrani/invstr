import type { Dashboard } from "../api";
import { money, pctPoints } from "../format";

function reloginIn(dueAt: string): string {
  const ms = new Date(dueAt).getTime() - Date.now();
  if (ms <= 0) return "re-login due now";
  const hours = Math.floor(ms / 3_600_000);
  if (hours < 48) return `re-login due in ${Math.max(hours, 1)} h`;
  return `re-login due in ${Math.floor(hours / 24)} days`;
}

export default function StatusBar({ data }: { data: Dashboard }) {
  const { account, gateway, last_run: run } = data;
  return (
    <>
      {data.problems.length > 0 && (
        <div className="banner" role="alert">
          <strong>Problems</strong>
          <ul>{data.problems.map((p) => <li key={p}>{p}</li>)}</ul>
        </div>
      )}
      <div className="cards">
        <div className="card">
          <div className="label">Account value</div>
          <b>{money(account.total_cad, "CAD")}</b>
          <div>{pctPoints(account.change_pct)} since start</div>
        </div>
        <div className="card">
          <div className="label">Cash</div>
          <b>{money(account.cad_cash, "CAD")}</b>
          <div>{money(account.usd_cash, "USD")}</div>
        </div>
        <div className="card">
          <div className="label">Open positions</div>
          <b>{account.open_count}</b>
        </div>
        <div
          className={`card${gateway?.relogin_warning ? " warn" : ""}`}
          data-testid="gateway"
        >
          <div className="label">IB Gateway</div>
          {gateway === null ? (
            <span className="muted">IB Gateway: not checked yet</span>
          ) : (
            <>
              <b>{gateway.connected ? "Connected" : "Disconnected"}</b>
              <div>{reloginIn(gateway.relogin_due_at)}</div>
            </>
          )}
        </div>
        <div className="card">
          <div className="label">Last run</div>
          {run === null ? (
            <span className="muted">no runs yet</span>
          ) : (
            <>
              <b>{run.market_date}</b>
              <div>
                {run.status}
                {run.sources.length > 0 && ` · ${[...new Set(run.sources.map((s) => s.source))].join(", ")}`}
              </div>
              <div className="muted">{new Date(run.finished_at ?? run.started_at).toLocaleString()}</div>
            </>
          )}
        </div>
      </div>
    </>
  );
}
