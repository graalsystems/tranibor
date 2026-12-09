import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import NewSkillPage from "@/app/skills/new/page";
import { api } from "@/lib/api";

/** Importing a skill has its own page (rule A, ADR 0265): a repository or a zip, then the skill's page. */
const push = vi.hoisted(() => vi.fn());
vi.mock("next/navigation", () => ({
  usePathname: () => "/skills/new",
  useRouter: () => ({ push, replace: vi.fn() }),
  useSearchParams: () => new URLSearchParams(""),
}));
vi.mock("@/lib/session", () => ({ useSession: () => ({ org: "acme", me: { email: "ada@acme.dev" } }) }));
vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  return { ...real, api: { ...real.api, importSkill: vi.fn() } };
});

function page() {
  const { container } = render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <NewSkillPage />
    </QueryClientProvider>,
  );
  const input = container.querySelector<HTMLInputElement>("input[type=file]");
  if (!input) throw new Error("no file input");
  return input;
}

const zip = new File(["PK"], "pdf.zip", { type: "application/zip" });

beforeEach(() => {
  vi.clearAllMocks();
});

describe("the skill import page", () => {
  it("offers both imports and a way back to the list", () => {
    page();
    expect(screen.getByText("Import from a repository")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "All skills" })).toHaveAttribute("href", "/skills");
  });

  it("opens the skill's page once its zip is published", async () => {
    vi.mocked(api.importSkill).mockResolvedValue({ slug: "pdf", latest_version: 2, status: "active", review_status: "approved" } as never);
    fireEvent.change(page(), { target: { files: [zip] } });
    await waitFor(() => expect(push).toHaveBeenCalledWith("/skills/pdf"));
    expect(api.importSkill).toHaveBeenCalledWith("acme", zip);
  });

  it("stays to say that a high-risk version waits for a second reviewer", async () => {
    vi.mocked(api.importSkill).mockResolvedValue({ slug: "pdf", latest_version: 1, status: "active", review_status: "pending_review" } as never);
    fireEvent.change(page(), { target: { files: [zip] } });
    expect(await screen.findByRole("status")).toHaveTextContent("pdf v1 published — high risk");
    expect(push).not.toHaveBeenCalled();
  });

  it("shows the server's refusal", async () => {
    vi.mocked(api.importSkill).mockRejectedValue(new Error("SKILL.md is missing"));
    fireEvent.change(page(), { target: { files: [zip] } });
    expect(await screen.findByText("SKILL.md is missing")).toBeInTheDocument();
  });
});
