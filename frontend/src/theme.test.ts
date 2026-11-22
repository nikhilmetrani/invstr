import { applyTheme, initTheme } from "./theme";

describe("theme", () => {
  beforeEach(() => { localStorage.clear(); applyTheme("auto"); });

  it("applies the cached theme at once, then the server's", async () => {
    localStorage.setItem("invstr.theme", "dark");
    vi.stubGlobal("fetch", vi.fn(async () =>
      new Response(JSON.stringify({ theme: "light", relogin_weekday: 6, starting_cash_cad: "1" }))));
    initTheme();
    expect(document.documentElement.dataset.theme).toBe("dark");
    await vi.waitFor(() => expect(document.documentElement.dataset.theme).toBe("light"));
    expect(localStorage.getItem("invstr.theme")).toBe("light");
  });

  it("keeps the cached theme when the server is unreachable", async () => {
    localStorage.setItem("invstr.theme", "dark");
    vi.stubGlobal("fetch", vi.fn(async () => { throw new Error("offline"); }));
    initTheme();
    await new Promise((r) => setTimeout(r, 0));
    expect(document.documentElement.dataset.theme).toBe("dark");
  });
});
