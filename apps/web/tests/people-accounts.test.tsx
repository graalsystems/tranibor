import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { PeopleAccountsCard } from "@/components/admin/people-accounts";
import { ApiError, api } from "@/lib/api";

/** #1679, ADR 0316: the platform administrator's form on the Identity page. */
vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  return {
    ...real,
    api: {
      ...real.api,
      searchPlatformUsers: vi.fn(),
      changePlatformUserEmail: vi.fn(),
      mergePlatformUser: vi.fn(),
    },
  };
});

const ada = {
  id: "u1",
  email: "ada@old.test",
  display_name: "ada",
  bound: true,
};
const ada2 = {
  id: "u2",
  email: "ada@new.test",
  display_name: "ada",
  bound: false,
};

function show() {
  render(
    <QueryClientProvider
      client={
        new QueryClient({ defaultOptions: { queries: { retry: false } } })
      }
    >
      <PeopleAccountsCard />
    </QueryClientProvider>,
  );
}

async function find() {
  fireEvent.click(screen.getByRole("button", { name: "Manage accounts" }));
  vi.mocked(api.searchPlatformUsers).mockResolvedValue({
    items: [ada, ada2],
    truncated: false,
  });
  fireEvent.change(screen.getByRole("textbox"), { target: { value: "ada" } });
  fireEvent.click(screen.getByRole("button", { name: "Search" }));
  await screen.findByText("ada@old.test");
}

describe("the people's accounts card", () => {
  it("changes an address and says when another account holds it", async () => {
    show();
    await find();
    fireEvent.click(screen.getAllByRole("button", { name: "Select" })[0]);
    fireEvent.change(screen.getByLabelText("New address"), {
      target: { value: "ada@held.test" },
    });
    vi.mocked(api.changePlatformUserEmail).mockRejectedValueOnce(
      new ApiError(409, {
        title: "State conflict",
        status: 409,
        code: "email_taken",
      }),
    );
    fireEvent.click(screen.getByRole("button", { name: "Change address" }));
    expect(
      await screen.findByText(/Another account holds that address/),
    ).toBeInTheDocument();
    expect(api.changePlatformUserEmail).toHaveBeenCalledWith(
      "u1",
      "ada@held.test",
    );
  });

  it("previews a merge, then merges", async () => {
    show();
    await find();
    fireEvent.click(screen.getAllByRole("button", { name: "Select" })[0]);
    fireEvent.click(
      screen.getByRole("button", { name: "Merge into this account" }),
    );
    vi.mocked(api.mergePlatformUser).mockResolvedValue({
      source: "u1",
      target: "u2",
      dry_run: true,
      moved: { memberships: 2 },
      dropped: { api_tokens: 1 },
      kept: {},
    });
    fireEvent.click(screen.getByRole("button", { name: "Preview" }));
    expect(
      await screen.findByText(/would move 2 rows and end or drop 1/),
    ).toBeInTheDocument();
    expect(api.mergePlatformUser).toHaveBeenLastCalledWith("u1", "u2", true);
    fireEvent.click(screen.getByRole("button", { name: "Merge and retire" }));
    await waitFor(() =>
      expect(api.mergePlatformUser).toHaveBeenLastCalledWith("u1", "u2", false),
    );
  });

  it("is hidden from a reader who is not a platform administrator", async () => {
    vi.mocked(api.searchPlatformUsers).mockRejectedValue(
      new ApiError(403, { title: "Forbidden", status: 403 }),
    );
    show();
    fireEvent.click(screen.getByRole("button", { name: "Manage accounts" }));
    fireEvent.change(screen.getByRole("textbox"), { target: { value: "ada" } });
    fireEvent.click(screen.getByRole("button", { name: "Search" }));
    await waitFor(() =>
      expect(screen.queryByTestId("people-accounts")).toBeNull(),
    );
  });
});
