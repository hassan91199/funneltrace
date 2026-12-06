"use client";

import { ContactForm } from "@/components/ContactForm";
import { sendLead } from "@/lib/api";

export default function ContactPage() {
  return (
    <>
      <header className="site-header">
        <span className="site-brand">Northline Home Services</span>
        <span className="site-tag">Heating · Cooling · Plumbing</span>
      </header>
      <main className="site-main">
        <section className="site-hero">
          <h1>Something broken at home? Tell us about it.</h1>
          <p>
            Furnace out, pipe burst, AC not keeping up, or a remodel you have been planning: write to us and a
            person will get back to you.
          </p>
        </section>
        <section className="site-card">
          <h2>Contact us</h2>
          <ContactForm onSend={async (fields) => void (await sendLead("web_form", fields))} />
        </section>
      </main>
      <footer className="site-footer">© Northline Home Services</footer>
    </>
  );
}
