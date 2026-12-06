import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { ContactForm } from "@/components/ContactForm";

async function fill(fields: Partial<Record<"Your name" | "Email" | "Phone" | "How can we help?", string>>) {
  for (const [label, value] of Object.entries(fields)) {
    await userEvent.type(screen.getByLabelText(label), value);
  }
}

describe("ContactForm", () => {
  it("sends what the visitor typed as a web form lead", async () => {
    const onSend = vi.fn().mockResolvedValue(undefined);
    render(<ContactForm onSend={onSend} />);
    await fill({
      "Your name": "Dana Cole",
      Email: "dana@example.com",
      Phone: "+1 555 010 0100",
      "How can we help?": "Our boiler is leaking.",
    });
    await userEvent.click(screen.getByRole("button", { name: "Send message" }));
    expect(onSend).toHaveBeenCalledWith({
      name: "Dana Cole",
      email: "dana@example.com",
      phone: "+1 555 010 0100",
      message: "Our boiler is leaking.",
    });
  });

  it("thanks the visitor and clears the form once it is sent", async () => {
    render(<ContactForm onSend={vi.fn().mockResolvedValue(undefined)} />);
    await fill({ "Your name": "Dana", Email: "d@example.com", "How can we help?": "Help" });
    await userEvent.click(screen.getByRole("button", { name: "Send message" }));
    expect(await screen.findByText(/thanks, dana/i)).toBeInTheDocument();
    expect(screen.queryByLabelText("Your name")).not.toBeInTheDocument();
  });

  it("asks for a way to reach them instead of sending without one", async () => {
    const onSend = vi.fn();
    render(<ContactForm onSend={onSend} />);
    await fill({ "Your name": "Dana", "How can we help?": "Help" });
    await userEvent.click(screen.getByRole("button", { name: "Send message" }));
    expect(screen.getByText("Please give an email address or a phone number.")).toBeInTheDocument();
    expect(onSend).not.toHaveBeenCalled();
  });

  it("shows the server's reason when the message is refused and keeps what was typed", async () => {
    const onSend = vi.fn().mockRejectedValue(new Error("email is invalid"));
    render(<ContactForm onSend={onSend} />);
    await fill({ "Your name": "Dana", Email: "d@example.com", "How can we help?": "Help" });
    await userEvent.click(screen.getByRole("button", { name: "Send message" }));
    expect(await screen.findByText("email is invalid")).toBeInTheDocument();
    expect(screen.getByLabelText("Your name")).toHaveValue("Dana");
  });

  it("never mentions FunnelTrace or a demo", () => {
    render(<ContactForm onSend={vi.fn()} />);
    expect(document.body.textContent).not.toMatch(/funneltrace|demo/i);
  });
});
