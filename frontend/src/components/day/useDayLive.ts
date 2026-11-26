import { useEffect, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { getDayLive } from "../../api";
import { marketOpen } from "../../market";

const POLL_MS = 60_000;

/** The live day page data, refetched every minute while the market is open. */
export function useDayLive(accountId: number) {
  // A one-minute tick re-checks the clock, so a page opened before 09:30 starts polling by itself.
  const [open, setOpen] = useState(() => marketOpen(new Date()));
  useEffect(() => {
    const t = setInterval(() => setOpen(marketOpen(new Date())), POLL_MS);
    return () => clearInterval(t);
  }, []);
  const live = useQuery({
    queryKey: ["day-live", accountId], queryFn: () => getDayLive(accountId),
    refetchInterval: open ? POLL_MS : false,
  });
  return { ...live, polling: open };
}
