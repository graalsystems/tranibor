import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { SectionRendue } from "@/components/admin/section";
import { SectionRowPage } from "@/components/admin/section-pages";
import { api } from "@/lib/api";
import type { AdminSection } from "@/lib/types";

/** What an extension's row actions say about their row (ADR 0032): where each applies, what each starts from. */
vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: vi.fn(), replace: vi.fn() }),
  usePathname: () => "/admin/x/acme-feeds",
}));
vi.mock("@/lib/session", () => ({
  useSession: () => ({ org: "acme", me: null }),
}));
vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  return {
    ...real,
    api: { ...real.api, sectionCall: vi.fn(), adminSections: vi.fn() },
  };
});

const feeds = [
  { id: "f1", name: "Running feed", paused: false },
  { id: "f2", name: "Halted feed", paused: true },
];

const gesture = (label: string, paused?: boolean) => ({
  kind: "action" as const,
  label,
  path: `/feeds/{id}/${label}`,
  ...(paused === undefined
    ? {}
    : { when: { key: "paused", equals: paused } }),
});

const section = {
  id: "acme-feeds",
  title: "Feeds",
  scope: "platform",
  permission: "platform:admin",
  blocks: [
    {
      kind: "table",
      title: "feeds",
      list: "/feeds",
      columns: [{ key: "name", label: "name" }],
      row_actions: [
        gesture("check"),
        gesture("pause", false),
        gesture("resume", true),
      ],
    },
  ],
} as AdminSection;

function mount(node: React.ReactNode) {
  render(
    <QueryClientProvider
      client={
        new QueryClient({ defaultOptions: { queries: { retry: false } } })
      }
    >
      {node}
    </QueryClientProvider>,
  );
}

const buttonsOf = (element: HTMLElement) =>
  within(element)
    .getAllByRole("button")
    .map((button) => button.textContent);

describe("a row action that applies to some rows only", () => {
  beforeEach(() => {
    vi.mocked(api.sectionCall).mockResolvedValue(feeds);
    vi.mocked(api.adminSections).mockResolvedValue([section]);
  });

  it("is offered in the list on the rows that hold the value, and only there", async () => {
    mount(<SectionRendue section={section} org="acme" />);
    const running = await screen.findByRole("row", { name: /Running feed/ });
    expect(buttonsOf(running)).toEqual(["check", "pause"]);
    const halted = screen.getByRole("row", { name: /Halted feed/ });
    expect(buttonsOf(halted)).toEqual(["check", "resume"]);
  });

  it("leaves the list to the row's own page on a phone, rather than scroll sideways", async () => {
    mount(<SectionRendue section={section} org="acme" />);
    const row = await screen.findByRole("row", { name: /Running feed/ });
    const cell = within(row).getByRole("button", { name: "pause" });
    expect(cell.closest("td")).toHaveClass("max-sm:hidden");
    expect(within(row).getByRole("link")).toHaveAttribute(
      "href",
      "/admin/x/acme-feeds/0/rows/f1",
    );
  });

  it("wraps a long value on the row's page, which a phone would otherwise scroll for", async () => {
    mount(<SectionRowPage id="acme-feeds" index="0" rowKey="f1" />);
    const value = await screen.findByText("Running feed");
    expect(value.closest("dl")).toHaveClass(
      "grid-cols-[max-content_minmax(0,1fr)]",
      "[&_dd]:wrap-anywhere",
    );
  });

  it("and on the row's own page", async () => {
    mount(<SectionRowPage id="acme-feeds" index="0" rowKey="f2" />);
    const page = await screen.findByTestId("admin-section-row");
    await within(page).findByRole("button", { name: "resume" });
    expect(buttonsOf(page)).toEqual(["check", "resume"]);
  });
});

const edit = {
  kind: "action" as const,
  label: "edit",
  path: "/feeds/{id}",
  method: "PATCH" as const,
  prefill: {
    name: "name",
    url: "settings.url",
    token: "secrets.token",
    key: "secrets.key",
  },
  params: {
    type: "object",
    required: ["name", "token"],
    properties: {
      name: { type: "string", title: "name" },
      url: { type: "string", title: "address" },
      token: { type: "string", format: "password", title: "token" },
      key: { type: "string", format: "password", title: "key" },
    },
  },
};

const editable = {
  ...section,
  blocks: [{ ...section.blocks[0], row_actions: [edit] }],
} as AdminSection;

describe("a row action that starts from its row", () => {
  beforeEach(() => {
    vi.mocked(api.sectionCall).mockReset();
    vi.mocked(api.sectionCall).mockResolvedValue([
      {
        id: "f1",
        name: "Running feed",
        settings: { url: "https://feeds.acme.example" },
        secrets: { token: "set", key: "missing" },
      },
    ]);
  });

  const open = async () => {
    mount(<SectionRendue section={editable} org="acme" />);
    fireEvent.click(await screen.findByRole("button", { name: "edit" }));
  };
  const sent = async () => {
    fireEvent.click(screen.getByRole("button", { name: "Confirm edit" }));
    await waitFor(() =>
      expect(vi.mocked(api.sectionCall).mock.calls.map((c) => c[0])).toContain(
        "PATCH",
      ),
    );
    return vi.mocked(api.sectionCall).mock.calls.find((c) => c[0] === "PATCH")![2];
  };

  it("shows the row's values, never a secret, and keeps a secret left empty", async () => {
    await open();
    expect(screen.getByLabelText(/^name/)).toHaveValue("Running feed");
    expect(screen.getByLabelText(/^address/)).toHaveValue(
      "https://feeds.acme.example",
    );
    const token = screen.getByLabelText(/^token/);
    expect(token).toHaveValue("");
    expect(token).toHaveAttribute("placeholder", "Set, leave empty to keep");
    expect(screen.getByLabelText(/^key/)).not.toHaveAttribute("placeholder");
    expect(await sent()).toEqual({
      name: "Running feed",
      url: "https://feeds.acme.example",
    });
  });

  it("sends a new secret when one is typed, and null for a value emptied", async () => {
    await open();
    fireEvent.change(screen.getByLabelText(/^token/), {
      target: { value: "fresh" },
    });
    fireEvent.change(screen.getByLabelText(/^address/), {
      target: { value: "" },
    });
    expect(await sent()).toEqual({
      name: "Running feed",
      url: null,
      token: "fresh",
    });
  });
});
