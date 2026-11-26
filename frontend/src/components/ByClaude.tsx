/** A small "by Claude" tag; the reason shows on hover and on focus (tap).
 * `nested` is for use inside another button or link: not focusable, the reason is read as hidden text. */
export default function ByClaude({ reason, nested }: { reason?: string | null; nested?: boolean }) {
  if (nested) {
    return (
      <span className="tag tag-claude by-claude" title={reason || undefined}>
        by Claude{reason && <>{" "}<span className="sr-only">({reason})</span></>}
      </span>
    );
  }
  return (
    <span className="tag tag-claude by-claude" title={reason || undefined} tabIndex={reason ? 0 : undefined}>by Claude</span>
  );
}
