import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { SectionRendue } from "@/components/admin/section";
import { api, ApiError } from "@/lib/api";
import type { AdminSection } from "@/lib/types";

vi.mock("@/lib/api", async (importOriginal) => {
  const original = await importOriginal<typeof import("@/lib/api")>();
  return { ...original, api: { ...original.api, sectionCall: vi.fn() } };
});

const sectionCall = vi.mocked(api.sectionCall);

/** The shape of the enterprise edition's `ee-organisations` creation: an action with a form. */
const section = {
  id: "ee-organisations",
  title: "Organisations",
  scope: "platform",
  permission: "platform:admin",
  blocks: [
    {
      kind: "action",
      label: "create an organisation",
      path: "/orgs",
      method: "POST",
      params: {
        type: "object",
        required: ["slug", "name"],
        properties: { slug: { type: "string", title: "slug" }, name: { type: "string", title: "name" } },
      },
    },
  ],
} as AdminSection;

function renderSection() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <SectionRendue section={section} org="diametral" />
    </QueryClientProvider>,
  );
}

function create(slug: string) {
  fireEvent.click(screen.getByRole("button", { name: "create an organisation" }));
  fireEvent.change(screen.getByLabelText(/^slug/), { target: { value: slug } });
  fireEvent.change(screen.getByLabelText(/^name/), { target: { value: "Renault" } });
  fireEvent.click(screen.getByRole("button", { name: "Confirm create an organisation" }));
}

describe("a section's action says it is running and says why it was refused (OR-1204-18)", () => {
  beforeEach(() => sectionCall.mockReset());

  it("cannot be pressed twice while the call runs", async () => {
    let answer: (value: unknown) => void = () => undefined;
    sectionCall.mockReturnValueOnce(new Promise((resolve) => (answer = resolve)));
    renderSection();
    create("renault");
    const running = await screen.findByRole("button", { name: "In progress: create an organisation…" });
    expect(running).toBeDisabled();
    fireEvent.click(running);
    expect(sectionCall).toHaveBeenCalledTimes(1);
    answer({ slug: "renault" });
    expect(await screen.findByText("create an organisation: done")).toBeInTheDocument();
  });

  it("draws the API's refusal as an alert, naming the field", async () => {
    sectionCall.mockRejectedValueOnce(
      new ApiError(422, {
        title: "Invalid request",
        detail:
          "the body or the parameters do not match the contract: slug: String should match pattern '^[a-z0-9][a-z0-9-]{0,62}$'",
      }),
    );
    renderSection();
    create("Renault");
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("slug: String should match pattern");
    await waitFor(() =>
      expect(screen.getByRole("button", { name: "Confirm create an organisation" })).toBeEnabled(),
    );
    expect(screen.getByLabelText(/^slug/)).toHaveValue("Renault");
  });
});
