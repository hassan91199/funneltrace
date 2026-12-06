export type TraceEvent = {
  id: number;
  type: string;
  lead_id: string | null;
  payload: Record<string, unknown>;
  created_at: string | null;
};

export type Tone = "info" | "success" | "error" | "muted";

export type Description = { title: string; detail?: string; tone: Tone };

// Every event type the backend emits; EventSource needs each named type registered.
export const EVENT_TYPES = [
  "lead_received",
  "dedup_decision",
  "scored",
  "score_failed",
  "drafted",
  "draft_failed",
  "draft_approved",
  "draft_rejected",
  "reply_sent",
  "reply_failed",
  "reply_logged",
  "message_ignored",
  "crm_synced",
  "crm_failed",
] as const;

export function mergeEvents(current: TraceEvent[], incoming: TraceEvent[]): TraceEvent[] {
  const seen = new Set(current.map((e) => e.id));
  const fresh = incoming.filter((e) => !seen.has(e.id));
  if (fresh.length === 0) return current;
  return [...current, ...fresh].sort((a, b) => a.id - b.id);
}

const text = (value: unknown): string => (value == null ? "" : String(value));

const CHANNELS: Record<string, string> = { web_form: "web form", whatsapp: "WhatsApp" };
const CRMS: Record<string, string> = { hubspot: "HubSpot" };
const FAILURE_REASONS: Record<string, string> = {
  recipient_not_allowed: "recipient is not on the allowed list",
  window_expired: "outside the 24-hour reply window",
  auth: "WhatsApp access token was rejected",
  rate_limit: "WhatsApp rate limit reached",
  not_configured: "WhatsApp is not configured",
  other: "delivery failed",
};
const ACTIONS: Record<string, string> = { create: "created", update: "updated" };

const lookup = (names: Record<string, string>, key: unknown): string => names[text(key)] ?? text(key);

/** How a channel id reads on screen: never the raw identifier. */
export const channelName = (channel: unknown): string => lookup(CHANNELS, channel);
const crmName = (crm: unknown): string => lookup(CRMS, crm);

export function describeEvent(event: TraceEvent): Description {
  const p = event.payload;
  switch (event.type) {
    case "lead_received":
      return { title: `Lead received via ${channelName(p.channel)}`, detail: text(p.message), tone: "info" };
    case "dedup_decision":
      return p.is_new
        ? { title: "New lead", tone: "info" }
        : { title: "Merged into existing lead", detail: text(p.match_reason), tone: "info" };
    case "scored":
      return {
        title: `Scored ${text(p.category)} (${Math.round(Number(p.confidence) * 100)}%)`,
        detail: text(p.reasoning),
        tone: "info",
      };
    case "score_failed":
      return { title: "Scoring failed", detail: text(p.error), tone: "error" };
    case "drafted":
      return { title: "Follow-up drafted, awaiting approval", detail: text(p.subject), tone: "info" };
    case "draft_failed":
      return { title: "Drafting failed", detail: text(p.error), tone: "error" };
    case "draft_approved":
      return { title: "Draft approved", tone: "success" };
    case "draft_rejected":
      return { title: "Draft rejected", tone: "muted" };
    case "reply_sent":
      return {
        title: `Reply sent on ${channelName(p.channel)} to ${text(p.to)}`,
        tone: "success",
      };
    case "reply_failed":
      return {
        title: `Reply not sent: ${lookup(FAILURE_REASONS, p.kind) || "delivery failed"}`,
        detail: text(p.error),
        tone: "error",
      };
    case "reply_logged":
      return {
        title: "Reply logged, not sent: email is not connected",
        detail: text(p.subject),
        tone: "info",
      };
    case "message_ignored":
      return {
        title: `${channelName(p.channel)} ${text(p.type)} message skipped`,
        detail: text(p.reason),
        tone: "muted",
      };
    case "crm_synced":
      return {
        title: `CRM write: ${crmName(p.crm)} ${lookup(ACTIONS, p.action)}`,
        detail: p.lifecycle_stage ? `Lifecycle stage: ${text(p.lifecycle_stage)}` : undefined,
        tone: "success",
      };
    case "crm_failed":
      return { title: `CRM write failed: ${crmName(p.crm)}`, detail: text(p.error), tone: "error" };
    default:
      return { title: event.type, tone: "muted" };
  }
}

export function leadNames(events: TraceEvent[]): Record<string, string> {
  const names: Record<string, string> = {};
  for (const e of events) {
    if (e.type === "lead_received" && e.lead_id && !(e.lead_id in names)) {
      names[e.lead_id] = text(e.payload.name);
    }
  }
  return names;
}

export type LeadContext = { channel: string; message: string };

/** The latest message each lead sent and where it came from, for showing next to a draft. */
export function leadContext(events: TraceEvent[]): Record<string, LeadContext> {
  const context: Record<string, LeadContext> = {};
  for (const e of events) {
    if (e.type === "lead_received" && e.lead_id) {
      context[e.lead_id] = { channel: channelName(e.payload.channel), message: text(e.payload.message) };
    }
  }
  return context;
}
