import type { Metadata } from "next";
import PitchVisuals from "./PitchVisuals";

export const metadata: Metadata = {
  title: "Heliotrope — IIT Indore Stage Presentation",
  description:
    "Interactive offline-ready stage visuals for Heliotrope coordinated EV, thermal, and atomic load scheduling.",
  robots: {
    index: false,
    follow: false,
  },
};

export default function PitchPage() {
  return <PitchVisuals />;
}
