import { useMutation, useQueryClient } from "@tanstack/react-query";
import { retryScan } from "../api";

/** "Try again" for the morning scan; refreshes the status and scan queries when done. */
export function useRetryScan() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: retryScan,
    onSettled: () => { for (const k of ["status", "scan", "scans"]) void qc.invalidateQueries({ queryKey: [k] }); },
  });
}
