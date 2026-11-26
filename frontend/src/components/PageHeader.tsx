import type { ReactNode } from "react";

/** Page title on the left, the page's main action on the right. Always at the top of the page. */
export default function PageHeader({ title, sub, children }: { title: ReactNode; sub?: ReactNode; children?: ReactNode }) {
  return (
    <div className="phdr">
      <div className="phdr-t">
        <h2>{title}</h2>
        {sub && <div className="phdr-sub">{sub}</div>}
      </div>
      {children && <div className="phdr-actions">{children}</div>}
    </div>
  );
}
