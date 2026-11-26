/** A small "by Claude" tag; the reason shows on hover and on focus (tap). */
export default function ByClaude({ reason }: { reason?: string | null }) {
  return (
    <span className="tag tag-claude by-claude" title={reason || undefined} tabIndex={reason ? 0 : undefined}>by Claude</span>
  );
}
