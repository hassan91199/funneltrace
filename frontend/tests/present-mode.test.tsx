import { render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("@/lib/api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/api")>()),
  listPendingDrafts: vi.fn().mockResolvedValue([]),
  decideDraft: vi.fn(),
  sendLead: vi.fn(),
}));
vi.mock("@/lib/useTrace", () => ({ useTrace: () => ({ events: [], connected: true }) }));

async function renderHome() {
  vi.resetModules(); // the flag is read once, when the module loads
  const { default: Home } = await import("@/app/page");
  return render(<Home />);
}

describe("presentation mode (NEXT_PUBLIC_PRESENT)", () => {
  beforeEach(() => vi.unstubAllEnvs());
  afterEach(() => vi.unstubAllEnvs());

  it("shows the lead panel by default", async () => {
    const { container } = await renderHome();
    expect(screen.getByRole("heading", { name: "Send a lead" })).toBeInTheDocument();
    expect(container.querySelector("main")).not.toHaveClass("present");
  });

  it("hides the lead panel and goes two-column when set to 1", async () => {
    vi.stubEnv("NEXT_PUBLIC_PRESENT", "1");
    const { container } = await renderHome();
    expect(screen.queryByRole("heading", { name: "Send a lead" })).not.toBeInTheDocument();
    expect(container.querySelector("main")).toHaveClass("present");
  });

  it("says the same thing about an empty inbox in both modes", async () => {
    await renderHome();
    const normal = (await screen.findByText(/no drafts waiting/i)).textContent;
    vi.stubEnv("NEXT_PUBLIC_PRESENT", "1");
    document.body.innerHTML = "";
    await renderHome();
    expect((await screen.findByText(/no drafts waiting/i)).textContent).toBe(normal);
  });

  it("never shows the word demo on screen", async () => {
    await renderHome();
    await screen.findByText(/no drafts waiting/i);
    expect(document.body.textContent).not.toMatch(/demo/i);
  });
});
