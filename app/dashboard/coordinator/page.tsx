import type { Metadata } from "next";
import FeederReplay from "./FeederReplay";

export const metadata: Metadata = {
  title: "Shared feeder coordinator | Heliotrope",
  description: "Compare EV and campus hostel dispatch on a capacity-limited feeder.",
};

export default async function CoordinatorPage({ searchParams }: {
  searchParams: Promise<Record<string, string | string[] | undefined>>;
}) {
  const query = await searchParams;
  return <FeederReplay
    initialScenario={query.scenario === "short-deadline" || query.scenario === "campus-microgrid" ? query.scenario : "shared-feeder"}
    initialObjective={query.objective === "balanced" || query.objective === "cost" ? query.objective : "carbon"}
    initialFairness={query.fairness === "AVG" ? "AVG" : "MAX"}
    initialDisruption={query.disruption === "true"}
    initialGuarantee={query.guarantee === "true"}
    initialSource={query.source === "audited" || query.source === "india" ? query.source : "live"}
  />;
}
