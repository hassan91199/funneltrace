import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

vi.mock("@/lib/api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/api")>()),
  listPendingDrafts: vi.fn().mockResolvedValue([]),
  decideDraft: vi.fn(),
}));
vi.mock("@/lib/useTrace", () => ({ useTrace: () => ({ events: [], connected: true }) }));

import Home from "@/app/(dashboard)/page";

describe("dashboard", () => {
  it("shows the inbox and the live trace and nothing that creates leads", async () => {
    const { container } = render(<Home />);
    expect(screen.getByRole("heading", { name: "Approval inbox" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Live trace" })).toBeInTheDocument();
    await screen.findByText(/no drafts waiting/i);
    expect(screen.queryByRole("textbox")).not.toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: /send a lead/i })).not.toBeInTheDocument();
    expect(container.querySelectorAll("section")).toHaveLength(2);
  });

  it("never shows the word demo", async () => {
    render(<Home />);
    await screen.findByText(/no drafts waiting/i);
    expect(document.body.textContent).not.toMatch(/demo/i);
  });
});
