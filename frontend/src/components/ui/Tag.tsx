import type { ReactNode } from "react";

export function Tag({ tone = "neutral", title, children }: {
  tone?: "neutral" | "up" | "down" | "warn" | "info" | "claude" | "line"; title?: string; children: ReactNode;
}) {
  return <span className={`tag tag-${tone}`} title={title}>{children}</span>;
}
