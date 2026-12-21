import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { HeldByNote } from "@/components/ticket/held-by";
import { ticketDetaille } from "@/mocks/data";

/**
 * S104-13 (ADR 0344 point 7): the work item says by itself which person's code session holds it, with no
 * second call, and why it is paused.
 */
describe("a work item held by a code session", () => {
  it("names the person, the time and why the item is paused", () => {
    render(<HeldByNote heldBy={{ code_session_id: "cs-1", user_display: "Léa Martin", since: new Date().toISOString() }} />);
    const note = screen.getByTestId("held-by").textContent ?? "";
    expect(note).toContain("Held by Léa Martin in a code session since");
    expect(note).toContain("paused while they work on it locally");
  });

  it("says a person when the session carries no name", () => {
    render(<HeldByNote heldBy={{ code_session_id: "cs-1", user_display: null, since: new Date().toISOString() }} />);
    expect(screen.getByTestId("held-by").textContent).toContain("Held by a person");
  });

  it("says nothing when no session holds it", () => {
    const { container } = render(<HeldByNote heldBy={null} />);
    expect(container.textContent).toBe("");
    expect(render(<HeldByNote />).container.textContent).toBe("");
  });

  it("is carried by the demo's item read alone", () => {
    expect(ticketDetaille("w1").held_by?.user_display).toBe("Léa Martin");
  });
});
