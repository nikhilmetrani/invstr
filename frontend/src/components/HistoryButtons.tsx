import { useEffect, useState } from "react";
import { useLocation, useNavigate, useNavigationType } from "react-router-dom";
import { IconButton } from "./ui";

const KEY = "invstr.history-max";
/** The router's position in this tab's history (BrowserRouter keeps it in history.state.idx). */
const idxNow = () => {
  const i = (window.history.state as { idx?: unknown } | null)?.idx;
  return typeof i === "number" ? i : 0;
};
const readMax = () => { try { return Number(sessionStorage.getItem(KEY)) || 0; } catch { return 0; } };
const writeMax = (n: number) => { try { sessionStorage.setItem(KEY, String(n)); } catch { /* storage blocked */ } };

/** Back and Forward like the browser's, at the start of the top bar on every page. A new page (PUSH) drops what was ahead, as browsers do. */
export default function HistoryButtons() {
  const navigate = useNavigate();
  const location = useLocation();
  const type = useNavigationType();
  const [pos, setPos] = useState({ idx: 0, max: 0 });
  useEffect(() => {
    const idx = idxNow();
    const max = type === "PUSH" ? idx : Math.max(readMax(), idx);
    writeMax(max);
    setPos({ idx, max });
  }, [location.key, type]);
  return (
    <div className="hist-btns">
      <IconButton icon="back" label="Back" title="Back" disabled={pos.idx <= 0} onClick={() => navigate(-1)} />
      <IconButton icon="chevron" label="Forward" title="Forward" disabled={pos.idx >= pos.max} onClick={() => navigate(1)} />
    </div>
  );
}
