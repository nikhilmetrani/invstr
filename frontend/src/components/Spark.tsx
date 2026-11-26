const W = 90;
const H = 22;

/** A small trend line for a list of values (oldest first): green when it ends at or above its start, red below. */
export default function Spark({ values }: { values: string[] }) {
  if (values.length < 2) return null;
  const nums = values.map(Number);
  const lo = Math.min(...nums);
  const span = Math.max(...nums) - lo || 1;
  const pts = nums.map((n, i) => `${((i / (nums.length - 1)) * (W - 2) + 1).toFixed(1)},${(H - 2 - ((n - lo) / span) * (H - 4)).toFixed(1)}`);
  const up = nums[nums.length - 1] >= nums[0];
  return (
    <svg className="spark" width={W} height={H} viewBox={`0 0 ${W} ${H}`} aria-hidden="true" focusable="false">
      <polyline points={pts.join(" ")} fill="none" stroke={up ? "var(--up)" : "var(--down)"} strokeWidth="1.5"
        strokeLinejoin="round" strokeLinecap="round" />
    </svg>
  );
}
