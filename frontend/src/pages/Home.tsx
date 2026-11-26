import { useQuery } from "@tanstack/react-query";
import { Link, useParams } from "react-router-dom";
import { getAccounts } from "../api";
import Shell from "../components/Shell";
import { Notice, Skeleton } from "../components/ui";
import DayHome from "./DayHome";
import InvestingHome from "./InvestingHome";

/** `/a/:id` serves both kinds of account: day accounts get the day layout. */
export default function Home() {
  const id = Number(useParams().accountId);
  const accounts = useQuery({ queryKey: ["accounts"], queryFn: getAccounts });
  // A stale cached list (an account was just created) must not flash "No account": wait for a fresh one.
  if (accounts.isPending || (accounts.isFetching && !accounts.isFetchedAfterMount)) return <Shell><Skeleton lines={6} /></Shell>;
  if (accounts.data && !accounts.isFetching && !accounts.data.some((a) => a.id === id)) {
    return (
      <Shell>
        <Notice tone="bad" title={`No account ${Number.isNaN(id) ? "" : id}`.trim()}
          action={<Link className="btn btn-secondary btn-sm" to="/all">Go to All accounts</Link>}>
          It may have been deleted. Pick another account from the list.
        </Notice>
      </Shell>
    );
  }
  const kind = accounts.data?.find((a) => a.id === id)?.kind;
  return kind === "DAY" ? <DayHome key={id} /> : <InvestingHome key={id} />;
}
