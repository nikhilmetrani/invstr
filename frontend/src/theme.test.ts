import { applyTheme, initTheme } from "./theme";
import css from "./theme.css?raw";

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

const TOKENS = [
  "paper", "surface", "sunken", "rule", "rule-strong", "ink", "ink-2", "ink-3", "up", "down", "warn", "accent",
  "claude", "on-ink", "shadow-pop", "shadow-drawer", "serif", "sans", "t-label", "t-meta", "t-small", "t-body",
  "t-title", "t-page", "t-stat", "t-hero", "s1", "s2", "s3", "s4", "s5", "s6", "s7", "r-ctl", "r-box", "r-pill",
];

function block(open: string): string {
  const i = css.indexOf(open);
  expect(i).toBeGreaterThanOrEqual(0);
  const start = css.indexOf("{", i);
  return css.slice(start + 1, css.indexOf("}", start));
}

describe("Ledger tokens", () => {
  it("defines every token on the bare :root", () => {
    const root = block("\n:root {");
    for (const t of TOKENS) expect(root, t).toContain(`--${t}:`);
  });

  it.each([[':root:not([data-theme="light"])'], [':root[data-theme="dark"]']])("redefines the dark palette in %s", (sel) => {
    const b = block(sel);
    expect(b).toContain("--paper: #121316");
    expect(b).toContain("--accent: #7aa7dc");
  });

  it("uses Source Serif 4 first", () => {
    expect(css).toMatch(/--serif:\s*"Source Serif 4"/);
  });
});
