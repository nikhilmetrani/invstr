import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { getStatus, startRun } from "../api";

/** The polled app status plus the shared "Run now" mutation. */
export function useStatus() {
  const qc = useQueryClient();
  const status = useQuery({
    queryKey: ["status"], queryFn: getStatus,
    refetchInterval: (q) => (q.state.data?.running ? 3_000 : 30_000),
  });
  const run = useMutation({
    mutationFn: startRun,
    onSettled: () => { for (const k of ["status", "runs", "dashboard", "history"]) void qc.invalidateQueries({ queryKey: [k] }); },
  });
  return { status, run };
}
export type RunMutation = ReturnType<typeof useStatus>["run"];
