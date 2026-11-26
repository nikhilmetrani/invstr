import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter, useLocation } from "react-router-dom";
import * as api from "../api";
import type { AppStatus, Notice } from "../api";
import { NoticeBell, NoticeList, NoticesProvider } from "./Notifications";
import { StatusBlock, StatusPill, statusLines } from "./Status";
import { useStatus } from "./useStatus";

vi.mock("../api", async (orig) => ({
  ...(await orig<typeof import("../api")>()),
  getStatus: vi.fn(), startRun: vi.fn(), dismissNotices: vi.fn(), restoreNotices: vi.fn(), retryScan: vi.fn(),
}));

const n = (over: Partial<Notice> = {}): Notice => ({
  key: "k1", tone: "warn", title: "Title one", detail: "Detail one", tickers: [], actions: [], ...over,
});
const status = (over: Partial<AppStatus> = {}): AppStatus => ({
  ibkr_enabled: false, gateway: null, running: false, notifications: [], dismissed: [],
  last_run: { id: 1, market_date: "2026-11-24", started_at: "", finished_at: "", status: "OK", sources: [],
    late: false, missing_symbols: [], message: "" },
  ...over,
});
const catchUp = n({
  key: "gap", tone: "bad", title: "Prices weren't updated", detail: "2 days skipped",
  actions: [{ kind: "run", label: "Catch up now" }, { kind: "link", label: "Open watchlists", to: "/watchlists" }],
});

function Where() { return <div data-testid="where">{useLocation().pathname + useLocation().hash}</div>; }
function wrap(ui: React.ReactNode, st: AppStatus) {
  vi.mocked(api.getStatus).mockResolvedValue(st);
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter><NoticesProvider>{ui}<Where /></NoticesProvider></MemoryRouter>
    </QueryClientProvider>,
  );
}
/** Renders NoticeList with live status/run (like the flyout does). */
function Live({ dismissAll }: { dismissAll?: boolean }) {
  const { status, run } = useStatus();
  return status.data ? <NoticeList status={status.data} run={run} onNavigate={() => {}} dismissAll={dismissAll} /> : null;
}

beforeEach(() => { vi.mocked(api.startRun).mockResolvedValue({}); });
afterEach(() => { vi.clearAllMocks(); });

describe("NoticeList", () => {
  it("renders title, detail and actions in order, primary first", async () => {
    wrap(<Live />, status({ notifications: [catchUp] }));
    expect(await screen.findByText("Prices weren't updated")).toBeInTheDocument();
    expect(screen.getByText("2 days skipped")).toBeInTheDocument();
    const btns = screen.getAllByRole("button", { name: /Catch up now/ }).concat(screen.getAllByRole("link", { name: "Open watchlists" }));
    expect(btns[0]).toHaveClass("btn-primary");
    expect(btns[1]).not.toHaveClass("btn-primary");
    expect(btns[1]).toHaveAttribute("href", "/watchlists");
  });

  it("shows when an item happened, muted", async () => {
    const t = new Date(); t.setHours(10, 30, 0, 0);
    wrap(<Live />, status({ notifications: [n({ key: "a", title: "With time", at: t.toISOString() }),
      n({ key: "b", title: "With day", day: new Date().toLocaleDateString("sv") }), n({ key: "c", title: "Neither" })] }));
    await screen.findByText("With time");
    expect(screen.getAllByTestId("nwhen").map((e) => e.textContent)).toEqual(["Today 10:30", "Today"]);
  });

  it("a busy scan retry shows a calm status note, not an alert", async () => {
    const scanN = n({ key: "scan:2026-11-25:US", title: "Morning scan didn't run today",
      actions: [{ kind: "scan", label: "Try again" }] });
    vi.mocked(api.retryScan).mockResolvedValue({ busy: true, message: "The app is catching up and will scan as soon as it's free." });
    wrap(<Live />, status({ notifications: [scanN] }));
    await userEvent.click(await screen.findByRole("button", { name: "Try again" }));
    expect(await screen.findByRole("status")).toHaveTextContent("catching up");
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("the run action calls startRun", async () => {
    wrap(<Live />, status({ notifications: [catchUp] }));
    await userEvent.click(await screen.findByRole("button", { name: "Catch up now" }));
    await waitFor(() => expect(api.startRun).toHaveBeenCalled());
  });

  it("the scan action calls retryScan and shows an error", async () => {
    const scanN = n({ key: "scan:2026-11-25:US", title: "Morning scan didn't run today",
      actions: [{ kind: "scan", label: "Try again" }] });
    vi.mocked(api.retryScan).mockRejectedValue(new api.ApiError(422, "no market open"));
    wrap(<Live />, status({ notifications: [scanN] }));
    await userEvent.click(await screen.findByRole("button", { name: "Try again" }));
    await waitFor(() => expect(api.retryScan).toHaveBeenCalled());
    expect(await screen.findByRole("alert")).toHaveTextContent("no market open");
  });

  it("disables run actions and says Updating… while running", async () => {
    wrap(<Live />, status({ running: true, notifications: [catchUp] }));
    expect(await screen.findByRole("button", { name: "Updating…" })).toBeDisabled();
  });

  it("x dismisses just that notification and updates the list", async () => {
    vi.mocked(api.dismissNotices).mockResolvedValue({ notifications: [], dismissed: [catchUp] });
    wrap(<Live />, status({ notifications: [catchUp] }));
    await userEvent.click(await screen.findByRole("button", { name: /^Dismiss: Prices weren't updated/ }));
    expect(api.dismissNotices).toHaveBeenCalledWith(["gap"]);
    expect(await screen.findByText("All caught up")).toBeInTheDocument();
    expect(screen.getByText(/1 dismissed/)).toBeInTheDocument();
  });

  it("Dismiss all dismisses every key", async () => {
    vi.mocked(api.dismissNotices).mockResolvedValue({ notifications: [], dismissed: [] });
    wrap(<Live dismissAll />, status({ notifications: [catchUp, n()] }));
    await userEvent.click(await screen.findByRole("button", { name: "Dismiss all" }));
    expect(api.dismissNotices).toHaveBeenCalledWith(["gap", "k1"]);
  });

  it("shows an error when the run action fails", async () => {
    vi.mocked(api.startRun).mockRejectedValue(new Error("Run is busy"));
    wrap(<Live />, status({ notifications: [catchUp] }));
    await userEvent.click(await screen.findByRole("button", { name: "Catch up now" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Run is busy");
  });

  it("Which stocks? appears with more than two tickers and reveals them all", async () => {
    const many = n({ key: "m", title: "No price for A, B and 2 more", tickers: ["A", "B", "C", "D"],
      actions: [{ kind: "run", label: "Retry now" }] });
    wrap(<Live />, status({ notifications: [many, n({ key: "two", title: "Two", tickers: ["A", "B"] })] }));
    await screen.findByText("No price for A, B and 2 more");
    expect(screen.getAllByRole("button", { name: "Which stocks?" })).toHaveLength(1);
    expect(screen.queryByText("A, B, C, D")).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Which stocks?" }));
    expect(screen.getByText("A, B, C, D")).toBeInTheDocument();
  });

  it("empty state names the last price update", async () => {
    wrap(<Live />, status());
    expect(await screen.findByText("All caught up")).toBeInTheDocument();
    expect(screen.getByText(/Prices updated Tue 24 Nov/)).toBeInTheDocument();
  });

  it("dismissed footer lists them with Restore", async () => {
    vi.mocked(api.restoreNotices).mockResolvedValue({ notifications: [n()], dismissed: [] });
    wrap(<Live />, status({ dismissed: [n()] }));
    await userEvent.click(await screen.findByRole("button", { name: "show" }));
    expect(screen.getByText("Title one")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Restore" }));
    expect(api.restoreNotices).toHaveBeenCalledWith(["k1"]);
    expect(await screen.findByText("Detail one")).toBeInTheDocument();
  });
});

describe("NoticeBell", () => {
  it("shows the count and hides the badge at 0", async () => {
    const { unmount } = wrap(<NoticeBell />, status({ notifications: [n(), n({ key: "k2" })] }));
    expect(await screen.findByTestId("bell-badge")).toHaveTextContent("2");
    unmount();
    wrap(<NoticeBell />, status());
    await screen.findByRole("button", { name: "Notifications" });
    expect(screen.queryByTestId("bell-badge")).not.toBeInTheDocument();
  });

  it("opens a dialog, closes on Escape, the close button and outside click", async () => {
    wrap(<div><NoticeBell /><p>outside</p></div>, status({ notifications: [n()] }));
    const bell = await screen.findByRole("button", { name: "Notifications" });
    expect(bell).toHaveAttribute("aria-expanded", "false");
    await userEvent.click(bell);
    expect(bell).toHaveAttribute("aria-expanded", "true");
    expect(screen.getByRole("dialog", { name: "Notifications" })).toBeInTheDocument();
    await userEvent.keyboard("{Escape}");
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    await userEvent.click(bell);
    await userEvent.click(screen.getByRole("button", { name: "Close" }));
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    await userEvent.click(bell);
    await userEvent.click(screen.getByText("outside"));
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("the flyout has a single header and a Dismiss all button", async () => {
    vi.mocked(api.dismissNotices).mockResolvedValue({ notifications: [], dismissed: [] });
    wrap(<NoticeBell />, status({ notifications: [catchUp, n()] }));
    await userEvent.click(await screen.findByRole("button", { name: "Notifications" }));
    const d = screen.getByRole("dialog", { name: "Notifications" });
    expect(within(d).getAllByText("Notifications")).toHaveLength(1);
    await userEvent.click(within(d).getByRole("button", { name: "Dismiss all" }));
    expect(api.dismissNotices).toHaveBeenCalledWith(["gap", "k1"]);
  });

  it("renders the flyout through a portal on document.body, with Dismiss all in its header", async () => {
    wrap(<div data-testid="page"><NoticeBell /></div>, status({ notifications: [catchUp, n()] }));
    await userEvent.click(await screen.findByRole("button", { name: "Notifications" }));
    const d = screen.getByRole("dialog", { name: "Notifications" });
    expect(d.parentElement).toBe(document.body);
    expect(screen.getByTestId("page")).not.toContainElement(d);
    const header = d.querySelector(".fh") as HTMLElement;
    expect(within(header).getByRole("button", { name: "Dismiss all" })).toBeInTheDocument();
    expect(within(header).getByText("2")).toBeInTheDocument();
    expect(d.querySelectorAll(".nhead")).toHaveLength(0);
  });

  it("a click inside the portal flyout does not close it", async () => {
    wrap(<NoticeBell />, status({ notifications: [n()] }));
    await userEvent.click(await screen.findByRole("button", { name: "Notifications" }));
    await userEvent.click(screen.getByText("Title one"));
    expect(screen.getByRole("dialog", { name: "Notifications" })).toBeInTheDocument();
  });

  it("a link action navigates and closes the flyout", async () => {
    wrap(<NoticeBell />, status({ notifications: [n({ actions: [{ kind: "link", label: "Open SHOP holding", to: "/a/1#holding-7" }] })] }));
    await userEvent.click(await screen.findByRole("button", { name: "Notifications" }));
    await userEvent.click(within(screen.getByRole("dialog")).getByRole("link", { name: "Open SHOP holding" }));
    expect(screen.getByTestId("where")).toHaveTextContent("/a/1#holding-7");
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("the sidebar's N to check button opens the flyout", async () => {
    wrap(<><NoticeBell /><StatusBlock /></>, status({ notifications: [n(), n({ key: "k2" })] }));
    await userEvent.click(await screen.findByRole("button", { name: "2 to check" }));
    expect(screen.getByRole("dialog", { name: "Notifications" })).toBeInTheDocument();
  });

  it("clicking N to check while the flyout is open leaves it open", async () => {
    wrap(<><NoticeBell /><StatusBlock /></>, status({ notifications: [n(), n({ key: "k2" })] }));
    const check = await screen.findByRole("button", { name: "2 to check" });
    await userEvent.click(check);
    await userEvent.click(check);
    expect(screen.getByRole("dialog", { name: "Notifications" })).toBeInTheDocument();
  });
});

describe("phone sheet", () => {
  it("the pill says Check N and the drawer holds status, Run now and the list", async () => {
    wrap(<StatusPill />, status({ notifications: [catchUp] }));
    const pill = await screen.findByRole("button", { name: "Status" });
    expect(pill).toHaveTextContent("Check 1");
    await userEvent.click(pill);
    const d = screen.getByRole("dialog", { name: "Status" });
    expect(within(d).getByRole("button", { name: "Run now" })).toBeInTheDocument();
    expect(within(d).getByText("Prices weren't updated")).toBeInTheDocument();
    expect(within(d).getByRole("button", { name: "Dismiss all" })).toBeInTheDocument();
  });

  it("the pill says OK with nothing to check", async () => {
    wrap(<StatusPill />, status());
    expect(await screen.findByRole("button", { name: "Status" })).toHaveTextContent("OK");
  });
});

describe("statusLines notifications", () => {
  it("N to check, bad when any is bad, warn otherwise (info counts), none at 0", () => {
    const line = (st: AppStatus) => statusLines(st).find((l) => l.text.endsWith("to check"));
    expect(line(status())).toBeUndefined();
    expect(line(status({ notifications: [n(), n({ key: "b", tone: "bad" }), n({ key: "i", tone: "info" })] })))
      .toMatchObject({ tone: "bad", text: "3 to check" });
    expect(line(status({ notifications: [n({ tone: "info" })] }))).toMatchObject({ tone: "warn", text: "1 to check" });
  });
});
