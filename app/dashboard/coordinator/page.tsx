import type { Metadata } from "next";
import { connection } from "next/server";
import FeederReplay from "./FeederReplay";

export const metadata: Metadata = {
  title: "Shared feeder coordinator | Heliotrope",
  description: "Compare EV and campus hostel dispatch on a capacity-limited feeder.",
};

export default async function CoordinatorPage() {
  await connection();
  return <FeederReplay />;
}
