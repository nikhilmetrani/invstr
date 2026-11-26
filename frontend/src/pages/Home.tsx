import { useQuery } from "@tanstack/react-query";
import { useParams } from "react-router-dom";
import { getAccounts } from "../api";
import Shell from "../components/Shell";
import DayHome from "./DayHome";
import InvestingHome from "./InvestingHome";

/** `/a/:id` serves both kinds of account: day accounts get the day layout. */
export default function Home() {
  const id = Number(useParams().accountId);
  const accounts = useQuery({ queryKey: ["accounts"], queryFn: getAccounts });
  if (accounts.isPending) return <Shell><p className="muted">Loading…</p></Shell>;
  const kind = accounts.data?.find((a) => a.id === id)?.kind;
  return kind === "DAY" ? <DayHome key={id} /> : <InvestingHome key={id} />;
}
