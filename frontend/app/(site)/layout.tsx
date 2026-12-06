import type { Metadata } from "next";
import type { ReactNode } from "react";

import "./site.css";

export const metadata: Metadata = {
  title: "Northline Home Services: heating, cooling and plumbing",
  description: "Tell us what is wrong and we will get back to you.",
};

export default function SiteLayout({ children }: { children: ReactNode }) {
  return <div className="site">{children}</div>;
}
