import type { Metadata } from "next";
import type { ReactNode } from "react";

import "../globals.css";

export const metadata: Metadata = {
  title: "FunnelTrace",
  description: "AI lead triage with human-approved follow-ups and a live decision trace",
};

export default function DashboardLayout({ children }: { children: ReactNode }) {
  return children;
}
