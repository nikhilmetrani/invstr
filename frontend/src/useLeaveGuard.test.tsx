import { useState } from "react";
import { fireEvent, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Link } from "react-router-dom";
import { describe, expect, it } from "vitest";
import { useLeaveGuard } from "./useLeaveGuard";
import { renderRoutes } from "./testing/router";

function Settings() {
  const [dirty, setDirty] = useState(false);
  const g = useLeaveGuard(dirty);
  return (
    <div>
      <p>settings page</p>
      <button onClick={() => setDirty((d) => !d)}>toggle</button>
      <Link to="/other">other</Link>
      <Link to="/settings#top">hash</Link>
      {g.blocked && (
        <div>
          <button onClick={g.stay}>stay</button>
          <button onClick={g.leave}>leave</button>
        </div>
      )}
    </div>
  );
}

const routes = [
  { path: "/settings", element: <Settings /> },
  { path: "/other", element: <p>other page</p> },
];

describe("useLeaveGuard", () => {
  it("blocks leaving to another page while dirty and leave() proceeds", async () => {
    renderRoutes(routes, "/settings");
    await userEvent.click(screen.getByText("toggle"));
    await userEvent.click(screen.getByText("other"));
    expect(screen.getByText("settings page")).toBeInTheDocument();
    await userEvent.click(screen.getByText("leave"));
    expect(screen.getByText("other page")).toBeInTheDocument();
  });

  it("stay() keeps the page", async () => {
    renderRoutes(routes, "/settings");
    await userEvent.click(screen.getByText("toggle"));
    await userEvent.click(screen.getByText("other"));
    await userEvent.click(screen.getByText("stay"));
    expect(screen.getByText("settings page")).toBeInTheDocument();
    expect(screen.queryByText("leave")).toBeNull();
  });

  it("a hash change on the same page is never blocked", async () => {
    const { router } = renderRoutes(routes, "/settings");
    await userEvent.click(screen.getByText("toggle"));
    await userEvent.click(screen.getByText("hash"));
    expect(router.state.location.hash).toBe("#top");
    expect(screen.queryByText("leave")).toBeNull();
  });

  it("not dirty never blocks", async () => {
    renderRoutes(routes, "/settings");
    await userEvent.click(screen.getByText("other"));
    expect(screen.getByText("other page")).toBeInTheDocument();
  });

  it("beforeunload is prevented only while dirty", async () => {
    renderRoutes(routes, "/settings");
    const fire = () => {
      const e = new Event("beforeunload", { cancelable: true });
      window.dispatchEvent(e);
      return e.defaultPrevented;
    };
    expect(fire()).toBe(false);
    await userEvent.click(screen.getByText("toggle"));
    expect(fire()).toBe(true);
    fireEvent.click(screen.getByText("toggle"));
    expect(fire()).toBe(false);
  });
});
