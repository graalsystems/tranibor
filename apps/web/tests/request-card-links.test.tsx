import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { RequestCard, keysOfField, keysOfRequest, linkKeys } from "@/components/ticket/request-card";
import { api } from "@/lib/api";
import type { WorkItemDto } from "@/lib/types";

/**
 * A request names other work items (`Depends on: LEARNING-4`): the card links them, with their title and
 * their state, so that whether a dependency is finished is read on the page. A link the request's text
 * carries is a link, not a line of Markdown.
 */
vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  return { ...real, api: { ...real.api, workItems: vi.fn() } };
});

const known: Record<string, Partial<WorkItemDto>> = {
  "LEARNING-4": { id: "i4", title: "Infisical vault", state: "done", state_display: "Done", state_outcome: "success" },
  "LEARNING-6": { id: "i6", title: "CI: GitHub App", state: "inbox", state_display: "To do" },
};

vi.mocked(api.workItems).mockImplementation(async (_slug, params) => {
  const key = params?.q ?? "";
  const item = known[key];
  return {
    items: item ? [{ tracker_key: key, ...item } as WorkItemDto] : [],
    meta: { has_more: false, next_cursor: null },
  } as Awaited<ReturnType<typeof api.workItems>>;
});

function renderCard(body: string, fields: Record<string, unknown>) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <RequestCard
        slug="learning"
        self="LEARNING-5"
        body={body}
        fields={fields}
        titles={{ depends_on: "Depends on", unblocks: "Unblocks" }}
      />
    </QueryClientProvider>,
  );
}

describe("RequestCard and the work items it names", () => {
  it("lists a field's work items as links with their title and their state", async () => {
    renderCard("Robots Harbor.", { depends_on: "LEARNING-4", unblocks: "LEARNING-6, LEARNING-99", number: "05" });
    const dependsOn = await screen.findByRole("link", { name: /LEARNING-4 Infisical vault/ });
    expect(dependsOn).toHaveAttribute("href", "/p/learning/items/i4");
    expect(screen.getByRole("link", { name: /LEARNING-6 CI: GitHub App/ })).toHaveAttribute("href", "/p/learning/items/i6");
    const fields = screen.getByLabelText("Fields of the request");
    expect(within(fields).getByText("Done")).toBeInTheDocument();
    expect(within(fields).getByText("To do")).toBeInTheDocument();
    // A key the project does not know stays text: never a dead link.
    expect(within(fields).getByText("LEARNING-99").closest("a")).toBeNull();
    expect(fields).toHaveTextContent("05");
  });

  it("links the text's keys and its https links, and shows no Markdown syntax", async () => {
    renderCard(
      "**Unblocks**: LEARNING-6 CI. Plan: [ticket 05](https://github.com/acme/learning/blob/main/PLAN.md)",
      {},
    );
    expect(await screen.findByRole("link", { name: "LEARNING-6" })).toHaveAttribute("href", "/p/learning/items/i6");
    const plan = screen.getByRole("link", { name: "ticket 05" });
    expect(plan).toHaveAttribute("href", "https://github.com/acme/learning/blob/main/PLAN.md");
    expect(plan).toHaveAttribute("target", "_blank");
    expect(screen.getByTestId("request-card")).not.toHaveTextContent("](");
  });

  it("never links a script, whatever the text says", () => {
    renderCard("[click](javascript:alert(1))", {});
    expect(screen.queryByRole("link", { name: "click" })).toBeNull();
  });
});

describe("keys of a request", () => {
  it("reads a field as keys only when it is nothing but keys", () => {
    expect(keysOfField("LEARNING-6, LEARNING-12")).toEqual(["LEARNING-6", "LEARNING-12"]);
    expect(keysOfField(["FON-1", "FON-2"])).toEqual(["FON-1", "FON-2"]);
    expect(keysOfField("see FON-1")).toBeNull();
    expect(keysOfField("05")).toBeNull();
    expect(keysOfField(true)).toBeNull();
  });

  it("gathers the keys of the fields and the text once each", () => {
    expect(keysOfRequest("After FON-1 and FON-2.", { a: "FON-1" })).toEqual(["FON-1", "FON-2"]);
  });

  it("leaves a key inside a link or code as it is", () => {
    const items = new Map([["FON-1", { id: "x" } as never]]);
    expect(linkKeys("FON-1 `FON-1` [FON-1](https://a.b/FON-1)", items, "fon")).toBe(
      "[FON-1](/p/fon/items/x) `FON-1` [FON-1](https://a.b/FON-1)",
    );
  });
});
