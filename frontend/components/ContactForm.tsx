"use client";

import { useState } from "react";

export type ContactFields = { name: string; email: string; phone: string; message: string };

type Props = { onSend: (fields: ContactFields) => Promise<void> };

export function ContactForm({ onSend }: Props) {
  const [fields, setFields] = useState<ContactFields>({ name: "", email: "", phone: "", message: "" });
  const [sending, setSending] = useState(false);
  const [error, setError] = useState("");
  const [thanks, setThanks] = useState("");

  const set = (key: keyof ContactFields) => (event: React.ChangeEvent<HTMLInputElement | HTMLTextAreaElement>) =>
    setFields((current) => ({ ...current, [key]: event.target.value }));

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    if (!fields.email.trim() && !fields.phone.trim()) {
      setError("Please give an email address or a phone number.");
      return;
    }
    setSending(true);
    setError("");
    try {
      await onSend(fields);
      setThanks(fields.name.trim());
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setSending(false);
    }
  }

  if (thanks) {
    return (
      <p className="form-thanks" role="status">
        Thanks, {thanks}. We have your message and will be in touch soon.
      </p>
    );
  }

  return (
    <form className="contact-form" onSubmit={submit}>
      <label>
        Your name
        <input required value={fields.name} onChange={set("name")} autoComplete="name" />
      </label>
      <div className="form-row">
        <label>
          Email
          <input type="email" value={fields.email} onChange={set("email")} autoComplete="email" />
        </label>
        <label>
          Phone
          <input type="tel" value={fields.phone} onChange={set("phone")} autoComplete="tel" />
        </label>
      </div>
      <label>
        How can we help?
        <textarea required rows={5} value={fields.message} onChange={set("message")} />
      </label>
      {error && (
        <p className="form-error" role="alert">
          {error}
        </p>
      )}
      <button type="submit" disabled={sending}>
        Send message
      </button>
    </form>
  );
}
