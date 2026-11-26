import { act, renderHook } from "@testing-library/react";
import { readSidebar, useSidebar } from "./useSidebar";

beforeEach(() => { localStorage.clear(); });
afterEach(() => { vi.restoreAllMocks(); });

describe("readSidebar", () => {
  it("defaults when storage is empty", () => {
    expect(readSidebar()).toEqual({ width: 208, collapsed: false });
  });
  it("defaults on bad JSON", () => {
    localStorage.setItem("invstr.sidebar", "oops");
    expect(readSidebar()).toEqual({ width: 208, collapsed: false });
  });
  it("defaults when storage throws", () => {
    vi.spyOn(Storage.prototype, "getItem").mockImplementation(() => { throw new Error("blocked"); });
    expect(readSidebar()).toEqual({ width: 208, collapsed: false });
  });
  it("clamps the width and ignores a non-number", () => {
    localStorage.setItem("invstr.sidebar", JSON.stringify({ width: 999, collapsed: true }));
    expect(readSidebar()).toEqual({ width: 320, collapsed: true });
    localStorage.setItem("invstr.sidebar", JSON.stringify({ width: "wide" }));
    expect(readSidebar()).toEqual({ width: 208, collapsed: false });
  });
});

describe("useSidebar", () => {
  it("clamps and stores the width", () => {
    const { result } = renderHook(() => useSidebar());
    act(() => result.current.setWidth(100));
    expect(result.current.width).toBe(180);
    expect(JSON.parse(localStorage.getItem("invstr.sidebar")!)).toEqual({ width: 180, collapsed: false });
  });
  it("toggles and resets", () => {
    const { result } = renderHook(() => useSidebar());
    act(() => { result.current.setWidth(300); result.current.toggle(); });
    expect(result.current.collapsed).toBe(true);
    act(() => result.current.reset());
    expect(result.current.width).toBe(208);
    expect(result.current.collapsed).toBe(true);
  });
});
