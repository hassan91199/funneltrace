import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it } from "vitest";

import { TracePanel } from "@/components/TracePanel";
import type { TraceEvent } from "@/lib/trace";

const ev = (id: number, type: string, lead: string, payload: Record<string, unknown> = {}): TraceEvent => ({
  id,
  type,
  lead_id: lead,
  payload,
  created_at: "2026-01-01T10:00:00Z",
});

const events = [
  ev(1, "lead_received", "A", { name: "Sarah", channel: "web_form", message: "furnace" }),
  ev(2, "lead_received", "B", { name: "Priya", channel: "whatsapp", message: "tune up" }),
  ev(3, "scored", "A", { category: "hot", confidence: 0.9, reasoning: "Urgent." }),
  ev(4, "crm_synced", "A", { crm: "hubspot", action: "create", external_id: "501", lifecycle_stage: "salesqualifiedlead" }),
];

describe("TracePanel", () => {
  it("lists every lead's events with the lead's name, in order", () => {
    render(<TracePanel events={events} connected />);
    const rows = screen.getAllByRole("listitem");
    expect(rows).toHaveLength(4);
    expect(within(rows[0]).getByText("Sarah")).toBeInTheDocument();
    expect(within(rows[3]).getByText("CRM write: HubSpot created")).toBeInTheDocument();
  });

  it("narrows to one lead's journey and back", async () => {
    render(<TracePanel events={events} connected />);
    await userEvent.selectOptions(screen.getByLabelText("Lead"), "B");
    expect(screen.getAllByRole("listitem")).toHaveLength(1);
    expect(screen.getByText("tune up")).toBeInTheDocument();
    await userEvent.selectOptions(screen.getByLabelText("Lead"), "");
    expect(screen.getAllByRole("listitem")).toHaveLength(4);
  });

  it("shows whether the live stream is connected", () => {
    const { rerender } = render(<TracePanel events={[]} connected />);
    expect(screen.getByText("Live")).toBeInTheDocument();
    rerender(<TracePanel events={[]} connected={false} />);
    expect(screen.getByText("Reconnecting…")).toBeInTheDocument();
  });
});

describe("TracePanel scroll alignment", () => {
  // jsdom does no layout, so fake the geometry: events 130px apart, 1000px of content in a 700px box.
  const original: Record<string, PropertyDescriptor | undefined> = {};
  let scrollTop = 0;
  const fake = (name: string, descriptor: PropertyDescriptor) => {
    if (!(name in original)) original[name] = Object.getOwnPropertyDescriptor(HTMLElement.prototype, name);
    Object.defineProperty(HTMLElement.prototype, name, { configurable: true, ...descriptor });
  };

  beforeEach(() => {
    scrollTop = 0;
    fake("scrollHeight", { get: () => 1000 });
    fake("clientHeight", { get: () => 700 });
    fake("offsetTop", {
      get() {
        const el = this as HTMLElement;
        return el.tagName === "LI" ? Array.from(el.parentElement!.children).indexOf(el) * 130 : 0;
      },
    });
    fake("scrollTop", {
      get: () => scrollTop,
      set(this: HTMLElement, v: number) {
        // Browsers clamp to scrollHeight - clientHeight, and clientHeight follows the height we set.
        scrollTop = Math.min(v, 1000 - (parseFloat(this.style.height) || 700));
      },
    });
  });

  afterEach(() => {
    for (const [name, d] of Object.entries(original)) {
      if (d) Object.defineProperty(HTMLElement.prototype, name, d);
      else delete (HTMLElement.prototype as unknown as Record<string, unknown>)[name];
      delete original[name];
    }
  });

  it("starts the visible list on a whole event, never mid-event, and keeps the newest in view", () => {
    const many = Array.from({ length: 8 }, (_, i) => ev(i + 1, "lead_received", "A", { name: "Sarah", channel: "web_form", message: "m" }));
    render(<TracePanel events={many} connected />);
    const list = screen.getByRole("list");
    // Plain scroll-to-bottom would stop at 300 (mid-event); the first whole event at or below that is #4 (top 390).
    expect(scrollTop).toBe(390);
    expect(list.style.height).toBe("610px");
  });

  it("leaves the list alone when everything fits", () => {
    fake("scrollHeight", { get: () => 500 });
    render(<TracePanel events={events} connected />);
    expect(screen.getByRole("list").style.height).toBe("");
  });
});
