import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { BrowserRouter, Link, Route, Routes, useLocation } from "react-router-dom";
import HistoryButtons from "./HistoryButtons";

function Where() { return <p data-testid="where">{useLocation().pathname}</p>; }

function renderAt(path: string) {
  window.history.replaceState(null, "", path);
  sessionStorage.clear();
  render(
    <BrowserRouter>
      <HistoryButtons />
      <Link to="/b">to b</Link>
      <Routes><Route path="*" element={<Where />} /></Routes>
    </BrowserRouter>,
  );
}

describe("HistoryButtons", () => {
  it("work like the browser's back and forward", async () => {
    renderAt("/a");
    const back = screen.getByRole("button", { name: "Back" });
    const fwd = screen.getByRole("button", { name: "Forward" });
    expect(back).toBeDisabled();
    expect(fwd).toBeDisabled();

    await userEvent.click(screen.getByRole("link", { name: "to b" }));
    expect(screen.getByTestId("where")).toHaveTextContent("/b");
    await waitFor(() => expect(back).toBeEnabled());
    expect(fwd).toBeDisabled();

    await userEvent.click(back);
    await waitFor(() => expect(screen.getByTestId("where")).toHaveTextContent("/a"));
    await waitFor(() => expect(back).toBeDisabled());
    expect(fwd).toBeEnabled();

    await userEvent.click(fwd);
    await waitFor(() => expect(screen.getByTestId("where")).toHaveTextContent("/b"));
    await waitFor(() => expect(fwd).toBeDisabled());
  });

  it("a new page after going back drops what was ahead", async () => {
    renderAt("/a");
    await userEvent.click(screen.getByRole("link", { name: "to b" }));
    await userEvent.click(screen.getByRole("button", { name: "Back" }));
    await waitFor(() => expect(screen.getByTestId("where")).toHaveTextContent("/a"));
    await userEvent.click(screen.getByRole("link", { name: "to b" }));
    await waitFor(() => expect(screen.getByRole("button", { name: "Forward" })).toBeDisabled());
  });
});
