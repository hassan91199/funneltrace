import { describe, expect, it } from "vitest";

import { EVENT_TYPES, channelName, describeEvent, leadContext, leadNames, mergeEvents, type TraceEvent } from "@/lib/trace";

const ev = (id: number, type: string, payload: Record<string, unknown> = {}, lead = "L1"): TraceEvent => ({
  id,
  type,
  lead_id: lead,
  payload,
  created_at: "2026-01-01T10:00:00Z",
});

describe("mergeEvents", () => {
  it("keeps events ordered by id and ignores ones it already has", () => {
    const merged = mergeEvents([ev(1, "a"), ev(3, "c")], [ev(2, "b"), ev(3, "c"), ev(4, "d")]);
    expect(merged.map((e) => e.id)).toEqual([1, 2, 3, 4]);
  });

  it("returns the same array when nothing is new", () => {
    const current = [ev(1, "a")];
    expect(mergeEvents(current, [ev(1, "a")])).toBe(current);
  });
});

describe("describeEvent", () => {
  it("explains scoring with category, confidence and reasoning", () => {
    const d = describeEvent(ev(1, "scored", { category: "hot", confidence: 0.92, reasoning: "Urgent." }));
    expect(d.title).toBe("Scored hot (92%)");
    expect(d.detail).toBe("Urgent.");
    expect(d.tone).toBe("info");
  });

  it("says whether a lead was merged and why", () => {
    const merged = describeEvent(ev(2, "dedup_decision", { is_new: false, match_reason: "same phone" }));
    expect(merged.title).toBe("Merged into existing lead");
    expect(merged.detail).toBe("same phone");
    expect(describeEvent(ev(3, "dedup_decision", { is_new: true, match_reason: null })).title).toBe("New lead");
  });

  it("shows the CRM write and flags failures", () => {
    const ok = describeEvent(
      ev(4, "crm_synced", { crm: "hubspot", action: "create", external_id: "501", lifecycle_stage: "salesqualifiedlead" }),
    );
    expect(ok.title).toBe("CRM write: HubSpot created");
    expect(ok.detail).toContain("salesqualifiedlead");
    expect(ok.detail).not.toContain("501");
    expect(describeEvent(ev(8, "crm_synced", { crm: "hubspot", action: "update" })).title).toBe(
      "CRM write: HubSpot updated",
    );
    expect(ok.tone).toBe("success");
    const bad = describeEvent(ev(5, "crm_failed", { crm: "hubspot", error: "HubSpot 401" }));
    expect(bad.tone).toBe("error");
    expect(bad.title).toBe("CRM write failed: HubSpot");
    expect(bad.detail).toBe("HubSpot 401");
  });

  it("says a WhatsApp reply was sent, to a masked number", () => {
    const d = describeEvent(ev(6, "reply_sent", { channel: "whatsapp", to: "•••• 0142", message_id: "wamid.1" }));
    expect(d.title).toBe("Reply sent on WhatsApp to •••• 0142");
    expect(d.tone).toBe("success");
  });

  it("explains why a reply was not delivered, in plain words", () => {
    const base = { channel: "whatsapp", to: "•••• 0142", error: "raw text from Meta" };
    const cases: [string, string][] = [
      ["recipient_not_allowed", "recipient is not on the allowed list"],
      ["window_expired", "outside the 24-hour reply window"],
      ["auth", "WhatsApp access token was rejected"],
      ["rate_limit", "WhatsApp rate limit reached"],
      ["not_configured", "WhatsApp is not configured"],
      ["other", "delivery failed"],
    ];
    for (const [kind, reason] of cases) {
      const d = describeEvent(ev(7, "reply_failed", { ...base, kind }));
      expect(d.title).toBe(`Reply not sent: ${reason}`);
      expect(d.detail).toBe("raw text from Meta");
      expect(d.tone).toBe("error");
    }
  });

  it("says a web-form reply was only logged because email is not connected", () => {
    const d = describeEvent(ev(8, "reply_logged", { channel: "web_form", to: "a@x.co", subject: "Re: hi" }));
    expect(d.title).toBe("Reply logged, not sent: email is not connected");
    expect(d.detail).toBe("Re: hi");
  });

  it("notes a message that was skipped", () => {
    const d = describeEvent(ev(9, "message_ignored", { channel: "whatsapp", type: "image", reason: "only text messages are handled" }));
    expect(d.title).toBe("WhatsApp image message skipped");
    expect(d.detail).toBe("only text messages are handled");
    expect(d.tone).toBe("muted");
  });

  it("registers every reply event with the live stream", () => {
    for (const type of ["reply_sent", "reply_failed", "reply_logged", "message_ignored"]) {
      expect(EVENT_TYPES).toContain(type);
    }
    expect(EVENT_TYPES).not.toContain("would_send");
  });

  it("falls back to the raw type for unknown events", () => {
    expect(describeEvent(ev(7, "something_new")).title).toBe("something_new");
  });
});

describe("leadNames", () => {
  it("maps lead ids to the name they arrived with", () => {
    const names = leadNames([ev(1, "lead_received", { name: "Sarah" }, "L1"), ev(2, "scored", {}, "L1")]);
    expect(names).toEqual({ L1: "Sarah" });
  });
});

describe("channelName", () => {
  it("never shows raw identifiers", () => {
    expect(channelName("web_form")).toBe("web form");
    expect(channelName("whatsapp")).toBe("WhatsApp");
    expect(describeEvent(ev(1, "lead_received", { channel: "whatsapp", message: "hi" })).title).toBe(
      "Lead received via WhatsApp",
    );
    expect(describeEvent(ev(2, "lead_received", { channel: "web_form", message: "hi" })).title).toBe(
      "Lead received via web form",
    );
  });
});

describe("leadContext", () => {
  it("keeps each lead's latest incoming message and its channel", () => {
    const context = leadContext([
      ev(1, "lead_received", { name: "Sarah", channel: "web_form", message: "furnace out" }, "L1"),
      ev(2, "scored", {}, "L1"),
      ev(3, "lead_received", { name: "Sarah M", channel: "whatsapp", message: "call me today" }, "L1"),
      ev(4, "lead_received", { name: "Priya", channel: "whatsapp", message: "tune up?" }, "L2"),
    ]);
    expect(context).toEqual({
      L1: { channel: "WhatsApp", message: "call me today" },
      L2: { channel: "WhatsApp", message: "tune up?" },
    });
  });
});
