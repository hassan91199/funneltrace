"use client";

import { useState } from "react";

import type { Draft } from "@/lib/api";
import type { LeadContext } from "@/lib/trace";

type Props = {
  drafts: Draft[];
  onDecide: (id: string, decision: "approve" | "reject") => Promise<void>;
  /** What each lead wrote and where, by lead id; optional because the trace may not have arrived yet. */
  context?: Record<string, LeadContext>;
};

export function Inbox({ drafts, onDecide, context = {} }: Props) {
  const [busy, setBusy] = useState<string | null>(null);
  const [errors, setErrors] = useState<Record<string, string>>({});

  async function decide(id: string, decision: "approve" | "reject") {
    setBusy(id);
    setErrors((prev) => Object.fromEntries(Object.entries(prev).filter(([key]) => key !== id)));
    try {
      await onDecide(id, decision);
    } catch (error) {
      setErrors((prev) => ({ ...prev, [id]: error instanceof Error ? error.message : String(error) }));
    } finally {
      setBusy(null);
    }
  }

  if (drafts.length === 0) {
    return <p className="empty">No drafts waiting. New leads appear here once scored.</p>;
  }

  return (
    <ul className="cards">
      {drafts.map((draft) => {
        const incoming = context[draft.lead_id];
        return (
        <li key={draft.id} className="card">
          <header>
            <strong>{draft.lead_name}</strong>
            {draft.category && <span className={`badge ${draft.category}`}>{draft.category}</span>}
            {draft.confidence != null && (
              <span className="muted">{Math.round(draft.confidence * 100)}% confident</span>
            )}
          </header>
          {incoming && (
            <div className="incoming">
              <span className="chip">{incoming.channel}</span>
              <p>{incoming.message}</p>
            </div>
          )}
          {draft.reasoning && (
            <p className="reasoning">
              <span className="label">Why this score</span>
              {draft.reasoning}
            </p>
          )}
          <div className="draft">
            <div className="subject">{draft.subject}</div>
            <div className="body">{draft.body}</div>
          </div>
          {errors[draft.id] && <p className="error">{errors[draft.id]}</p>}
          <footer>
            <button className="approve" disabled={busy === draft.id} onClick={() => decide(draft.id, "approve")}>
              Approve
            </button>
            <button className="reject" disabled={busy === draft.id} onClick={() => decide(draft.id, "reject")}>
              Reject
            </button>
          </footer>
        </li>
        );
      })}
    </ul>
  );
}
