// SPDX-License-Identifier: Apache-2.0
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import {
  cleanup,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { CodePage } from "@/components/code/page";
import { WorkLocally } from "@/components/code/work-locally";
import { NAV, orgGroups } from "@/components/shell/navigation";
import { api } from "@/lib/api";
import { itemCommand } from "@/lib/code-sessions";
import { codeSessionsApi, resetCodeSessions } from "@/mocks/code-sessions";

/** The door Code (S104-23, ADR 0344): its entry, its page, and the card on a work item. */
const session = vi.hoisted(() => ({
  orgs: [] as Record<string, unknown>[],
  role: "org_admin",
}));
vi.mock("@/lib/session", () => ({
  useSession: () => ({
    org: "acme",
    orgs: session.orgs,
    me: {
      memberships: [
        {
          org: "acme",
          role: session.role,
          user_id: "u1",
          email: "a@example.com",
        },
      ],
    },
  }),
}));
vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  return { ...real, api: { ...real.api, listMyCodeSessions: vi.fn() } };
});

const setting = (value: "on" | "off" | undefined) => {
  session.orgs = [{ slug: "acme", name: "Acme", code_sessions: value }];
};
function wrap(node: React.ReactNode) {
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

beforeEach(() => {
  vi.clearAllMocks();
  cleanup();
  resetCodeSessions();
  session.role = "org_admin";
  vi.mocked(api.listMyCodeSessions).mockImplementation(
    async (org) =>
      codeSessionsApi(
        "GET",
        `/me/code-sessions?org=${org}`,
        undefined,
      ) as never,
  );
});

describe("the entry Code in the navigation", () => {
  const hrefs = (code: boolean) =>
    orgGroups(undefined, { code }).flatMap((g) => g.entries.map((e) => e.href));

  it("follows Ask, in the Work group, while the organisation opened code sessions", () => {
    expect(NAV.some((n) => n.href === "/code")).toBe(true);
    const work = orgGroups(undefined, { code: true })[0]!.entries.map(
      (e) => e.href,
    );
    expect(work[work.indexOf("/ask") + 1]).toBe("/code");
  });

  it("is absent while they are off or unknown", () => {
    expect(hrefs(false)).not.toContain("/code");
    expect(hrefs(false)).toContain("/ask");
    expect(
      orgGroups().flatMap((g) => g.entries.map((e) => e.href)),
    ).not.toContain("/code");
  });
});

describe("the page /code", () => {
  it("shows the three commands and the person's sessions, newest first, with status, project, item, tool, credential and spend", async () => {
    setting("on");
    wrap(<CodePage />);
    expect(screen.getByTestId("code-install").textContent).toBe(
      `curl -fsSL ${window.location.origin}/cli/install.sh | sh`,
    );
    expect(screen.getByTestId("code-login").textContent).toBe("tranibor login");
    expect(screen.getByTestId("code-project").textContent).toBe(
      "tranibor code --project <slug>",
    );
    expect(screen.getByTestId("code-item").textContent).toBe(
      "tranibor code --item <KEY>",
    );
    expect(screen.getAllByRole("button", { name: /^Copy: / }).length).toBe(4);
    await waitFor(() =>
      expect(screen.getAllByTestId("my-code-session").length).toBeGreaterThan(
        1,
      ),
    );
    const first = screen.getAllByTestId("my-code-session")[0]!;
    expect(first.getAttribute("data-session")).toBe("cs-3e8a1f20");
    const row = within(first);
    expect(row.getByText("Open")).toBeTruthy();
    expect(row.getByText("billing-api")).toBeTruthy();
    expect(
      row.getByRole("link", { name: "BILL-42" }).getAttribute("href"),
    ).toBe("/p/billing-api/items/w1");
    expect(row.getByText("claude-code")).toBeTruthy();
    expect(row.getByText("Organisation's key")).toBeTruthy();
    expect(row.getByTestId("my-code-session-spend").textContent).toContain(
      "1.37",
    );
    expect(api.listMyCodeSessions).toHaveBeenCalledWith("acme");
  });

  it("shows a calm note to an administrator, with the link to Administration, when code sessions are off", () => {
    setting("off");
    wrap(<CodePage />);
    const note = screen.getByTestId("code-sessions-off");
    expect(note.textContent).toContain("has not opened code sessions");
    expect(within(note).getByRole("link").getAttribute("href")).toBe(
      "/admin/code-sessions",
    );
    expect(screen.queryByTestId("code-install")).toBeNull();
    expect(api.listMyCodeSessions).not.toHaveBeenCalled();
  });

  it("tells another member to ask an administrator, with no link", () => {
    setting(undefined);
    session.role = "contributor";
    wrap(<CodePage />);
    const note = screen.getByTestId("code-sessions-off");
    expect(note.textContent).toContain("An administrator turns them on");
    expect(within(note).queryByRole("link")).toBeNull();
  });
});

describe("the card on a work item", () => {
  it("offers the command with the item's key", () => {
    setting("on");
    wrap(<WorkLocally itemKey="BILL-42" closed={false} />);
    expect(screen.getByTestId("work-locally-command").textContent).toBe(
      "tranibor code --item BILL-42",
    );
  });

  it("quotes a key that has a # or a /", () => {
    setting("on");
    wrap(<WorkLocally itemKey="acme/sandbox#34" closed={false} />);
    expect(screen.getByTestId("work-locally-command").textContent).toBe(
      "tranibor code --item 'acme/sandbox#34'",
    );
    expect(itemCommand("it's#1")).toBe("tranibor code --item 'it'\\''s#1'");
  });

  it("is absent when code sessions are off or the item is closed", () => {
    setting("off");
    wrap(<WorkLocally itemKey="BILL-42" closed={false} />);
    expect(screen.queryByTestId("work-locally")).toBeNull();
    cleanup();
    setting("on");
    wrap(<WorkLocally itemKey="BILL-42" closed />);
    expect(screen.queryByTestId("work-locally")).toBeNull();
  });
});
