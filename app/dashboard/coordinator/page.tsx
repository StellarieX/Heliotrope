import type { Metadata } from "next";
import FeederReplay from "./FeederReplay";

export const metadata: Metadata = {
  title: "Shared feeder coordinator | Heliotrope",
  description: "Compare six charging bays on a shared feeder and replay a missed start.",
};

export default async function CoordinatorPage({ searchParams }: {
  searchParams: Promise<Record<string, string | string[] | undefined>>;
}) {
  const query = await searchParams;
  return <FeederReplay
    initialScenario={query.scenario === "short-deadline" ? "short-deadline" : "shared-feeder"}
    initialFairness={query.fairness === "AVG" ? "AVG" : "MAX"}
    initialDisruption={query.disruption === "true"}
    initialGuarantee={query.guarantee === "true"}
    initialSource={query.source === "audited" || query.source === "india" ? query.source : "live"}
  />;
}
