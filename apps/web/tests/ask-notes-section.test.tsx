import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { ASK_NOTES_MAX, AskNotesSection } from "@/components/project-settings/ask-notes-section";

/** The notes for Ask (S63-66): owners edit, everyone else reads; the cap is said and held. */
const memberships = { current: [] as { org: string; project_slug: string | null; role: string }[] };
const base = { id: "p", slug: "dev", org: "acme", name: "Dev", status: "active", config: { slug: "dev", org: "acme" }, assistant_notes: "Client ACME" };

vi.mock("@/lib/session", () => ({
  useSession: () => ({ me: { memberships: memberships.current }, orgs: [], org: "acme", selectOrg: vi.fn(), deconnecter: vi.fn() }),
}));
const updateProject = vi.fn(async (_slug: string, body: { assistant_notes?: string | null }) => ({ ...base, assistant_notes: body.assistant_notes ?? null }));
vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  return { ...real, api: { ...real.api, project: vi.fn(async () => structuredClone(base)), updateProject: (...a: Parameters<typeof updateProject>) => updateProject(...a) } };
});

function mount() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <AskNotesSection slug="dev" />
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  updateProject.mockClear();
  window.localStorage.clear();
});

describe("the notes for Ask", () => {
  it("lets a project owner write them, and sends only the notes", async () => {
    memberships.current = [{ org: "acme", project_slug: "dev", role: "project_owner" }];
    mount();
    const box = await screen.findByRole("textbox", { name: "Notes for Ask" });
    expect(box).toHaveValue("Client ACME");
    fireEvent.change(box, { target: { value: "Answer in French" } });
    fireEvent.click(screen.getByRole("button", { name: "Save notes" }));
    await waitFor(() => expect(updateProject).toHaveBeenCalledWith("dev", { assistant_notes: "Answer in French" }));
    expect(await screen.findByRole("status")).toHaveTextContent("Notes saved");
  });

  it("shows them read-only, without a save button, to someone who cannot edit the project", async () => {
    memberships.current = [{ org: "acme", project_slug: "dev", role: "viewer" }];
    mount();
    const box = await screen.findByRole("textbox", { name: "Notes for Ask" });
    expect(box).toHaveValue("Client ACME");
    expect(box).toHaveAttribute("readonly");
    expect(screen.queryByRole("button", { name: "Save notes" })).toBeNull();
    expect(screen.getByText("Only the project's owners can edit these notes.")).toBeInTheDocument();
  });

  it("refuses to send more than the cap", async () => {
    memberships.current = [{ org: "acme", project_slug: null, role: "org_admin" }];
    mount();
    const box = await screen.findByRole("textbox", { name: "Notes for Ask" });
    fireEvent.change(box, { target: { value: "x".repeat(ASK_NOTES_MAX + 1) } });
    expect(screen.getByRole("button", { name: "Save notes" })).toBeDisabled();
    fireEvent.submit(box.closest("form")!);
    expect(updateProject).not.toHaveBeenCalled();
  });

  it("speaks French when the locale is French", async () => {
    window.localStorage.setItem("tranibor.locale", "fr");
    memberships.current = [{ org: "acme", project_slug: "dev", role: "project_owner" }];
    mount();
    expect(await screen.findByRole("button", { name: "Enregistrer les notes" })).toBeInTheDocument();
  });
});
