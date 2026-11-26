import { useRef, useState, type KeyboardEvent, type PointerEvent } from "react";
import { SIDE_MAX, SIDE_MIN, SIDE_STEP } from "./useSidebar";

/** The sidebar's right edge: drag, arrow keys, Home/End, double-click to reset. */
export default function SideResizer({ width, onWidth, onReset }: { width: number; onWidth: (n: number) => void; onReset: () => void }) {
  const start = useRef<{ x: number; w: number } | null>(null);
  const [drag, setDrag] = useState(false);
  const down = (e: PointerEvent<HTMLDivElement>) => {
    if (e.button !== 0) return;
    start.current = { x: e.clientX, w: width };
    e.currentTarget.setPointerCapture?.(e.pointerId);
    setDrag(true);
  };
  const move = (e: PointerEvent<HTMLDivElement>) => {
    if (start.current) onWidth(start.current.w + e.clientX - start.current.x);
  };
  const up = (e: PointerEvent<HTMLDivElement>) => {
    start.current = null;
    e.currentTarget.releasePointerCapture?.(e.pointerId);
    setDrag(false);
  };
  const key = (e: KeyboardEvent<HTMLDivElement>) => {
    const to = e.key === "ArrowLeft" ? width - SIDE_STEP : e.key === "ArrowRight" ? width + SIDE_STEP
      : e.key === "Home" ? SIDE_MIN : e.key === "End" ? SIDE_MAX : null;
    if (to === null) return;
    e.preventDefault();
    onWidth(to);
  };
  return (
    <div role="separator" aria-orientation="vertical" aria-label="Resize sidebar" tabIndex={0}
      aria-valuemin={SIDE_MIN} aria-valuemax={SIDE_MAX} aria-valuenow={width}
      className={drag ? "side-resizer dragging" : "side-resizer"}
      onPointerDown={down} onPointerMove={move} onPointerUp={up} onPointerCancel={up}
      onDoubleClick={onReset} onKeyDown={key} />
  );
}
