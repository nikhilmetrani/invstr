import { statusLines } from "./Status";
import type { AppStatus } from "../api";

const base: AppStatus = {
  ibkr_enabled: true, running: false, problems: [],
  gateway: { connected: true, checked_at: new Date().toISOString(), last_connected_at: null,
    relogin_due_at: "2026-11-29T06:00:00Z", relogin_warning: false },
  last_run: { id: 1, market_date: "2026-11-20", started_at: "", finished_at: "", status: "OK", sources: [],
    late: false, missing_symbols: [], message: "" },
};
const texts = (st: AppStatus) => statusLines(st).map((l) => `${l.tone}:${l.text}`);

describe("statusLines", () => {
  it("all good", () => {
    expect(texts(base)).toEqual(["ok:IBKR connected", "ok:Prices updated"]);
  });
  it("Yahoo-only mode has no gateway line", () => {
    expect(texts({ ...base, ibkr_enabled: false, gateway: null })).toEqual(["ok:Prices updated"]);
  });
  it("gateway down, re-login due, not checked", () => {
    expect(texts({ ...base, gateway: { ...base.gateway!, connected: false } })[0]).toBe("bad:IBKR not connected");
    expect(texts({ ...base, gateway: { ...base.gateway!, relogin_warning: true } })[0]).toBe("warn:IBKR re-login due");
    expect(texts({ ...base, gateway: null })[0]).toBe("warn:IBKR not checked yet");
  });
  it("runs: running, none, failed, partial, plus problems", () => {
    expect(texts({ ...base, running: true })[1]).toBe("warn:Updating prices…");
    expect(texts({ ...base, last_run: null })[1]).toBe("warn:No price update yet");
    expect(texts({ ...base, last_run: { ...base.last_run!, status: "FAILED" } })[1]).toBe("bad:Price update failed");
    expect(texts({ ...base, last_run: { ...base.last_run!, status: "PARTIAL" } })[1]).toBe("warn:Price update incomplete");
    expect(texts({ ...base, problems: ["a", "b"] })[2]).toBe("warn:2 problems");
  });
});
