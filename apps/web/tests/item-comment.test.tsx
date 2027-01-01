import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { Suspense } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import WorkItemPage from "@/app/p/[slug]/items/[id]/page";
import { api, ApiError } from "@/lib/api";
import type { WorkItemDto } from "@/lib/types";

/** A person comments on a work item from its page (S63-83b), over a fake API. */
vi.mock("next/navigation", () => ({
  useRouter: () => ({ replace: vi.fn(), push: vi.fn() }),
  usePathname: () => "/p/fon/items/w1",
  useSearchParams: () => new URLSearchParams(),
}));
vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  const none = () => Promise.resolve([]);
  return {
    ...real,
    api: {
      ...real.api,
      workItem: vi.fn(),
      timeline: vi.fn(),
      handOffs: vi.fn(none),
      runs: vi.fn(none),
      connectors: vi.fn(),
      artifacts: vi.fn(none),
      journey: vi.fn().mockResolvedValue({ work_item_id: "w1", state: "done", closed: true, graph: { nodes: [], edges: [] }, process: [], moves: [], steps: [] }),
      workflowNamed: vi.fn().mockResolvedValue({ name: "onboarding", version: 1, yaml: "", json: { metadata: {} } }),
      workflows: vi.fn(none),
      me: vi.fn(),
      project: vi.fn().mockResolvedValue({ id: "p1", slug: "fon", org: "acme", name: "fon" }),
      createWorkItemComment: vi.fn(),
    },
  };
});
vi.mock("@/lib/sse", () => ({ useEventStream: () => ({ events: [], connected: false, error: null }) }));

const params = Object.assign(Promise.resolve({ slug: "fon", id: "w1" }), { status: "fulfilled", value: { slug: "fon", id: "w1" } });

const item = {
  id: "w1",
  project_slug: "fon",
  tracker_key: "FON-7",
  title: "Léa leaves on Friday",
  state: "done",
  workflow_name: "onboarding",
  created_at: "2026-11-03T10:00:00Z",
  closed_at: "2026-11-04T10:00:00Z",
  totals: {},
} as unknown as WorkItemDto;

const person = (role: string) => ({ id: "u1", email: "lea@acme.dev", display_name: "Léa", memberships: [{ org: "acme", role }] });

function page({ role = "contributor", tracker = "github", over = {} as Partial<WorkItemDto> } = {}) {
  vi.mocked(api.workItem).mockResolvedValue({ ...item, ...over });
  vi.mocked(api.me).mockResolvedValue(person(role) as never);
  vi.mocked(api.connectors).mockResolvedValue([{ id: "c1", kind: "tracker", type: tracker, config: {} }] as never);
  return render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <Suspense fallback={null}>
        <WorkItemPage params={params} />
      </Suspense>
    </QueryClientProvider>,
  );
}

async function write(text: string) {
  fireEvent.click(await screen.findByRole("button", { name: "Comment" }));
  const form = screen.getByTestId("confirmation");
  const field = within(form).getByRole("textbox");
  fireEvent.change(field, { target: { value: text } });
  return { form, field };
}

const send = (form: HTMLElement) => act(async () => void fireEvent.click(within(form).getByRole("button", { name: "Send" })));

const NOTICE = "Public in the project's tracker, signed with your address.";

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(api.timeline).mockResolvedValue({ items: [], meta: { has_more: false, next_cursor: null } } as never);
});

describe("a comment on a work item's page (S63-83b)", () => {
  it("posts the text of a many-line field on an ended work item, confirms with the tracker's link and clears it", async () => {
    vi.mocked(api.createWorkItemComment).mockResolvedValue({ ref: "9", tracker: "github", posted_to_tracker: true, url: "https://github.com/acme/fon/issues/7" });
    page();
    const { form, field } = await write("Done on our side.\nThe laptop is back.");
    expect(field.tagName).toBe("TEXTAREA");
    expect(field).toHaveAttribute("maxlength", "10000");
    // Enter is a new line of the text, not the gesture.
    fireEvent.keyDown(field, { key: "Enter" });
    expect(api.createWorkItemComment).not.toHaveBeenCalled();
    await send(form);
    expect(api.createWorkItemComment).toHaveBeenCalledWith("w1", "Done on our side.\nThe laptop is back.", expect.any(String));
    const status = await screen.findByRole("status");
    expect(status).toHaveTextContent("Comment posted.");
    expect(within(status).getByRole("link", { name: "Open in the tracker" })).toHaveAttribute("href", "https://github.com/acme/fon/issues/7");
    fireEvent.click(screen.getByRole("button", { name: "Comment" }));
    expect(within(screen.getByTestId("confirmation")).getByRole("textbox")).toHaveValue("");
  });

  it("re-reads the timeline after the comment", async () => {
    vi.mocked(api.createWorkItemComment).mockResolvedValue({ ref: "e1", tracker: "internal", posted_to_tracker: false, url: "https://tranibor.test/p/fon/items/w1" });
    page({ tracker: "internal" });
    const { form } = await write("Noted.");
    await waitFor(() => expect(api.timeline).toHaveBeenCalledTimes(1));
    await send(form);
    await waitFor(() => expect(api.timeline).toHaveBeenCalledTimes(2));
    // Kept by the platform: the link would only lead to this page.
    expect(within(screen.getByRole("status")).queryByRole("link")).toBeNull();
  });

  it("says the comment is public when the tracker is outside", async () => {
    page();
    const { form } = await write("x");
    expect(form).toHaveTextContent(NOTICE);
  });

  it.each([
    ["the internal tracker", { tracker: "internal" }],
    ["an imported work item", { over: { imported: true } as Partial<WorkItemDto> }],
    // A fan-out's child: the API keeps its comments on the timeline although the tracker is outside (#3818).
    ["a work item whose comments stay here", { over: { comments_stay_here: true } as Partial<WorkItemDto> }],
  ])("says nothing of a public comment for %s", async (_, options) => {
    page(options);
    const { form } = await write("x");
    expect(form).not.toHaveTextContent(NOTICE);
  });

  it.each([
    [403, "Your role on this project does not allow it"],
    [409, "FON-7 carries restricted content"],
    [422, "a line starts with `/close`"],
  ])("shows the API's message of a %s and keeps the text", async (status, detail) => {
    vi.mocked(api.createWorkItemComment).mockRejectedValue(new ApiError(status, { title: "Refused", detail }));
    page();
    const { form, field } = await write("/close");
    await send(form);
    expect(await within(form).findByRole("alert")).toHaveTextContent(detail.replaceAll("`", ""));
    expect(field).toHaveValue("/close");
    expect(screen.queryByRole("status")).toBeNull();
  });

  it("sends the same key with the same text again, and a new one for another text or a new comment", async () => {
    const lost = new ApiError(502, { title: "Bad gateway", detail: "no answer" });
    const taken = { ref: "9", tracker: "github", posted_to_tracker: true, url: "https://github.com/acme/fon/issues/7" };
    vi.mocked(api.createWorkItemComment).mockRejectedValueOnce(lost).mockRejectedValueOnce(lost).mockResolvedValue(taken);
    page();
    const { form, field } = await write("Done.");
    await send(form);
    await send(form);
    fireEvent.change(field, { target: { value: "Done, twice." } });
    await send(form);
    const again = await write("Done, twice.");
    await send(again.form);
    const keys = vi.mocked(api.createWorkItemComment).mock.calls.map((call) => call[2]);
    expect(keys).toHaveLength(4);
    expect(keys[0]).toBeTruthy();
    expect(keys[1]).toBe(keys[0]);
    expect(keys[2]).not.toBe(keys[1]);
    expect(keys[3]).not.toBe(keys[2]);
  });

  it("is offered to who may control the project's work items, not to who may only read them", async () => {
    const offered = page();
    expect(await screen.findByRole("button", { name: "Comment" })).toBeInTheDocument();
    offered.unmount();
    vi.mocked(api.project).mockClear();
    page({ role: "viewer" });
    await screen.findByRole("heading", { name: "Léa leaves on Friday" });
    await waitFor(() => expect(api.project).toHaveBeenCalled());
    await act(async () => {});
    expect(screen.queryByRole("button", { name: "Comment" })).toBeNull();
  });
});

describe("the messages received since a work item was opened (S112-64)", () => {
  it("lists them under the comments, as written", async () => {
    page({
      over: {
        received_messages: [
          { at: "2026-11-03T11:00:00Z", via: "message", sender: "+33600000000", text: "It is the <b>kitchen</b> tap" },
          { at: "2026-11-03T12:00:00Z", via: "call", sender: "+33600000000", text: "" },
        ],
      },
    });

    const list = await screen.findByRole("list", { name: "Messages received since the request" });
    const rows = within(list).getAllByRole("listitem");
    expect(rows).toHaveLength(2);
    expect(rows[0]!.textContent).toContain("It is the <b>kitchen</b> tap");
    expect(rows[0]!.textContent).toContain("+33600000000");
    expect(rows[1]!.textContent).toContain("Missed call");
  });

  it("draws nothing when there is none", async () => {
    page();
    await screen.findByRole("button", { name: "Comment" });
    expect(screen.queryByRole("list", { name: "Messages received since the request" })).toBeNull();
  });
});
