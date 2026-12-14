import { fireEvent, waitFor } from "@testing-library/react";

/** The list a picker's field opens, or null while it is closed. */
export const listOf = (field: HTMLElement) => document.getElementById(field.getAttribute("aria-controls") ?? "");

/** The values a picker offers, in order; what `free` adds for the text as typed is one of them. */
export const offered = (field: HTMLElement) =>
  [...(listOf(field)?.querySelectorAll<HTMLElement>("[role=option]") ?? [])].map((o) => o.dataset.value);

/** Opens a picker and presses the option that holds `value`, once the list has it. */
export async function pick(field: HTMLElement, value: string): Promise<void> {
  fireEvent.click(field);
  await waitFor(() => {
    if (!offered(field).includes(value)) throw new Error(`no option ${value} in [${offered(field).join(", ")}]`);
  });
  fireEvent.click(listOf(field)!.querySelector(`[data-value="${value}"]`)!);
}

/** The values already chosen in a picker of several. */
export const picked = (field: HTMLElement) =>
  [...(field.parentElement?.querySelectorAll<HTMLElement>("[data-testid=picked]") ?? [])].map((o) => o.dataset.value);
