import { ResearchContent } from "../ResearchNote";
import { useCopyRequest } from "../useResearch";

/** The research notes of the stock, inline. */
export default function ResearchTab({ symbolId, accountId }: { symbolId: number; accountId: number }) {
  const { copy, ui } = useCopyRequest(accountId);
  return (
    <div className="stock-research">
      <ResearchContent symbolId={symbolId} onCopy={() => copy(symbolId)} />
      {ui}
    </div>
  );
}
