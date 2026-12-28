import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen } from "@testing-library/react";
import { useState } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import {
  NO_RESERVATION,
  ReservationFields,
  reservationBody,
  type Reservation,
} from "@/components/connectors/reservation";
import { api } from "@/lib/api";
import { pick } from "./pick";

/** ADR 0393: whom a new instance is kept for, chosen with the project picker and kept by its id. */
vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  return { ...real, api: { ...real.api, allProjects: vi.fn() } };
});

function Fields({ said }: { said: (value: Reservation) => void }) {
  const [value, setValue] = useState(NO_RESERVATION);
  return (
    <ReservationFields
      org="acme"
      value={value}
      onChange={(next) => (setValue(next), said(next))}
    />
  );
}

function show(said: (value: Reservation) => void = vi.fn()) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  render(
    <QueryClientProvider client={client}>
      <Fields said={said} />
    </QueryClientProvider>,
  );
  return screen.getByRole("combobox", { name: "Reserve to a project" });
}

beforeEach(() => {
  vi.mocked(api.allProjects).mockResolvedValue([
    { id: "p-1", slug: "hr", name: "HR", config: {} },
  ] as never);
});

describe("the reservation of a new instance", () => {
  it("keeps the project's id, and nothing once no project is chosen again", async () => {
    const said = vi.fn();
    const field = show(said);
    await pick(field, "hr");
    expect(said).toHaveBeenLastCalledWith({ project: "p-1", servesAs: "" });
    await pick(field, "");
    expect(said).toHaveBeenLastCalledWith(NO_RESERVATION);
    expect(reservationBody(NO_RESERVATION)).toEqual({});
    expect(screen.queryByLabelText(/Name its workflows use/)).toBeNull();
  });

  it("shows why the projects could not be listed", async () => {
    vi.mocked(api.allProjects).mockRejectedValue(new Error("no projects today"));
    fireEvent.click(show());
    expect(await screen.findByText("no projects today")).toBeInTheDocument();
  });
});
