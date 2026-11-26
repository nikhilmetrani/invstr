import type { ReactNode } from "react";

export function Notice({ tone = "idle", title, children, action }: {
  tone?: "idle" | "ok" | "warn" | "bad"; title: string; children?: ReactNode; action?: ReactNode;
}) {
  const cls = tone === "warn" || tone === "bad" ? `notice ${tone}` : "notice";
  return (
    <div className={cls} role={tone === "bad" ? "alert" : "status"}>
      <span className={tone === "ok" ? "dot" : `dot ${tone}`} aria-hidden="true" />
      <div className="body"><b>{title}</b>{children}</div>
      {action}
    </div>
  );
}
