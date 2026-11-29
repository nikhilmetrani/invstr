import { useQuery } from "@tanstack/react-query";
import { getDayStrategies, getStrategiesFull, type AccountKind } from "../../api";
import { describeDayStrategy } from "../../dayStrategyText";
import { describeStrategy } from "../../strategyText";
import type { StrategyRow } from "./StrategiesSection";

/** The non-archived strategies of `kind` as StrategiesSection rows; waits while `kind` is undefined. */
export function useStrategyRows(kind: AccountKind | undefined) {
  const isDay = kind === "DAY";
  return useQuery({
    queryKey: ["strategies", isDay ? "day" : "investing-active", "settings-rows"],
    enabled: kind !== undefined,
    queryFn: async (): Promise<StrategyRow[]> => isDay
      ? (await getDayStrategies(false)).map((r) => ({
        id: r.id, name: r.name, text: r.rules_text ?? describeDayStrategy(r.definition), direction: r.definition.direction ?? "LONG",
      }))
      : (await getStrategiesFull(false)).map((r) => ({
        id: r.id, name: r.name, text: r.definition ? describeStrategy(r.definition) : "", direction: r.definition?.direction ?? "LONG",
      })),
  });
}
