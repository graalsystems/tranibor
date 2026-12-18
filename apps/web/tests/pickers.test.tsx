import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { useState, type ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { Confirmation } from "@/components/confirmed-gesture";
import { Combobox, MultiCombobox, optionMatches } from "@/components/pickers/combobox";
import {
  EmailsPicker,
  GroupPicker,
  GroupsPicker,
  MemberPicker,
  ProjectGroupsPicker,
  ProjectPicker,
} from "@/components/pickers/directory";
import { api } from "@/lib/api";
import { listOf, offered, pick, picked } from "./pick";

/**
 * The pickers every form names a project, a group or a person with (OR-1213-01): suggestions as one types, the
 * keyboard, what a field accepts beyond the list, and what it says of it.
 */
vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  return { ...real, api: { ...real.api, allProjects: vi.fn(), orgGroups: vi.fn(), members: vi.fn() } };
});

const FRUITS = [
  { value: "apple", label: "Apple" },
  { value: "creme", label: "Crème brûlée", detail: "dessert" }, // lang: fr-ok
  { value: "pear", label: "Pear" },
];

function wrap(ui: ReactNode) {
  return render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>{ui}</QueryClientProvider>,
  );
}

function One(props: Partial<Parameters<typeof Combobox>[0]> & { start?: string; said?: (v: string) => void }) {
  const { start = "", said, ...rest } = props;
  const [value, setValue] = useState(start);
  return (
    <Combobox aria-label="Fruit" options={FRUITS} {...rest} value={value} onChange={(v) => (setValue(v), said?.(v))} />
  );
}
function Many(props: Partial<Parameters<typeof MultiCombobox>[0]> & { start?: string[]; said?: (v: string[]) => void }) {
  const { start = [], said, ...rest } = props;
  const [value, setValue] = useState(start);
  return (
    <MultiCombobox aria-label="Fruit" options={FRUITS} {...rest} value={value} onChange={(v) => (setValue(v), said?.(v))} />
  );
}
const type = (text: string) => fireEvent.change(screen.getByLabelText("Fruit"), { target: { value: text } });
const key = (name: string) => fireEvent.keyDown(screen.getByLabelText("Fruit"), { key: name });

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(api.allProjects).mockResolvedValue([
    { slug: "billing", name: "Billing API", config: { groups: ["finance"] } },
    { slug: "hr", name: "HR", config: { groups: ["finance", "people"] } },
    { slug: "web", name: "", config: {} },
  ] as never);
  vi.mocked(api.orgGroups).mockResolvedValue({ items: [{ slug: "release-captains", name: "Release captains" }] } as never);
  vi.mocked(api.members).mockResolvedValue({
    items: [
      { user_id: "u1", email: "lea@acme.dev", display_name: "Léa Martin", org: "acme", role: "contributor" },
      { user_id: "u1", email: "lea@acme.dev", display_name: "Léa Martin", org: "acme", project_slug: "hr", role: "viewer" },
      { user_id: "u2", email: "max@acme.dev", org: "acme", role: "contributor" },
    ],
    meta: { has_more: true, next_cursor: "c" },
  } as never);
});

describe("one value", () => {
  it("matches every word, in the name, the detail or the value, whatever the accents", () => {
    expect(FRUITS.filter((f) => optionMatches(f, "brulee des")).map((f) => f.value)).toEqual(["creme"]);
  });

  it("opens on a click with every option, narrows as one types, and Enter takes the first match", () => {
    const said = vi.fn();
    render(<One said={said} />);
    const field = screen.getByLabelText("Fruit");
    expect(field).toHaveAttribute("aria-expanded", "false");
    fireEvent.click(field);
    expect(offered(field)).toEqual(["apple", "creme", "pear"]);
    type("cre");
    expect(offered(field)).toEqual(["creme"]);
    expect(field.getAttribute("aria-activedescendant")).toBe(listOf(field)!.querySelector("[role=option]")!.id);
    key("Enter");
    expect(said.mock.calls).toEqual([["creme"]]);
    expect(field).toHaveValue("Crème brûlée"); // lang: fr-ok
    expect(field).toHaveAttribute("aria-expanded", "false");
  });

  it("moves with the arrows, and wraps", () => {
    const said = vi.fn();
    render(<One said={said} />);
    key("ArrowDown");
    key("ArrowDown");
    key("ArrowUp");
    key("Enter");
    expect(said).toHaveBeenCalledWith("pear");
  });

  it("keeps only an option: text that names none is dropped on leaving, a name typed in full is taken", () => {
    const said = vi.fn();
    render(<One start="apple" said={said} />);
    const field = screen.getByLabelText("Fruit");
    type("kiwi");
    expect(screen.getByRole("status")).toHaveTextContent("Nothing matches.");
    fireEvent.blur(field);
    expect(said).not.toHaveBeenCalled();
    expect(field).toHaveValue("Apple");
    type("pear");
    fireEvent.blur(field);
    expect(said.mock.calls).toEqual([["pear"]]);
  });

  it("is emptied by clearing the text, unless there is always one chosen", () => {
    const said = vi.fn();
    const { unmount } = render(<One start="apple" said={said} />);
    type("");
    fireEvent.blur(screen.getByLabelText("Fruit"));
    expect(said.mock.calls).toEqual([[""]]);
    unmount();
    said.mockClear();
    render(<One start="apple" always said={said} />);
    type("");
    fireEvent.blur(screen.getByLabelText("Fruit"));
    expect(said).not.toHaveBeenCalled();
    expect(screen.getByLabelText("Fruit")).toHaveValue("Apple");
  });

  it("words the answer none, and offers it first", () => {
    render(<One start="apple" emptyLabel="Any fruit" />);
    const field = screen.getByLabelText("Fruit");
    fireEvent.click(field);
    expect(offered(field)).toEqual(["", "apple", "creme", "pear"]);
    fireEvent.click(screen.getByRole("option", { name: "Any fruit" }));
    expect(field).toHaveValue("Any fruit");
  });

  it("a free field holds what is typed at once, and says the list does not know it", () => {
    const said = vi.fn();
    render(<One free unknownHint="Not a known fruit" said={said} />);
    type("kiwi ");
    expect(said).toHaveBeenLastCalledWith("kiwi");
    expect(screen.getByRole("option")).toHaveTextContent("Use “kiwi”Not a known fruit");
    type("Pear");
    fireEvent.blur(screen.getByLabelText("Fruit"));
    expect(said).toHaveBeenLastCalledWith("pear");
  });

  it("Escape closes the list and leaves the confirmation around it open", () => {
    const cancel = vi.fn();
    render(<Confirmation question={<One />} confirmer="Go" action={async () => {}} onAnnuler={cancel} />);
    const field = screen.getByLabelText("Fruit");
    fireEvent.click(field);
    fireEvent.keyDown(field, { key: "Escape" });
    expect(field).toHaveAttribute("aria-expanded", "false");
    expect(cancel).not.toHaveBeenCalled();
    fireEvent.keyDown(field, { key: "Escape" });
    expect(cancel).toHaveBeenCalled();
  });
});

describe("several values", () => {
  it("adds chips, leaves out what is chosen, and takes the last back with Backspace", async () => {
    const said = vi.fn();
    render(<Many said={said} />);
    const field = screen.getByLabelText("Fruit");
    await pick(field, "apple");
    // Closed once chosen: the list would cover the button below the field.
    expect(field).toHaveAttribute("aria-expanded", "false");
    type("pear");
    key("Enter");
    expect(picked(field)).toEqual(["apple", "pear"]);
    fireEvent.click(field);
    expect(offered(field)).toEqual(["creme"]);
    key("Backspace");
    expect(picked(field)).toEqual(["apple"]);
    fireEvent.click(screen.getByRole("button", { name: "Remove Apple" }));
    expect(said).toHaveBeenLastCalledWith([]);
  });

  it("splits a pasted list, each value once; only a free field keeps what it does not know", () => {
    const { unmount } = render(<Many />);
    type("Apple, kiwi, apple");
    expect(picked(screen.getByLabelText("Fruit"))).toEqual(["apple"]);
    unmount();
    render(<Many free />);
    type("Apple, kiwi, apple");
    expect(picked(screen.getByLabelText("Fruit"))).toEqual(["apple", "kiwi"]);
  });

  it("keeps what is typed when the focus leaves, so a Save pressed next has it", () => {
    render(<Many free />);
    type("kiwi");
    fireEvent.blur(screen.getByLabelText("Fruit"));
    expect(picked(screen.getByLabelText("Fruit"))).toEqual(["kiwi"]);
  });

  it("Enter in an empty field is the form's, and not while something is typed", () => {
    render(<Many free />);
    expect(key("Enter")).toBe(true);
    type("kiwi");
    expect(key("Enter")).toBe(false);
  });
});

describe("the organisation's directory", () => {
  it("projects: by name, with the slug below, from every page of the list", async () => {
    const change = vi.fn();
    wrap(<ProjectPicker org="acme" aria-label="Project" value="" onChange={change} />);
    await pick(screen.getByLabelText("Project"), "billing");
    expect(api.allProjects).toHaveBeenCalledWith("acme");
    expect(change).toHaveBeenCalledWith("billing");
  });

  it("projects: an archived one is not offered", async () => {
    vi.mocked(api.allProjects).mockResolvedValue([
      { slug: "billing", name: "Billing API", status: "active", config: {} },
      { slug: "old", name: "Old probe", status: "archived", config: {} },
    ] as never);
    wrap(<ProjectPicker org="acme" aria-label="Project" value="" onChange={vi.fn()} />);
    const field = screen.getByLabelText("Project");
    await waitFor(() => expect(api.allProjects).toHaveBeenCalled());
    fireEvent.focus(field);
    fireEvent.click(field);
    expect(await screen.findByRole("option", { name: /Billing API/ })).toBeInTheDocument();
    expect(screen.queryByRole("option", { name: /Old probe/ })).toBeNull();
  });

  it("project groups: those the projects declare, with who has each, and a warning on any other", async () => {
    wrap(<ProjectGroupsPicker org="acme" aria-label="Groups" value={[]} onChange={vi.fn()} />);
    const field = screen.getByLabelText("Groups");
    fireEvent.click(field);
    await waitFor(() => expect(offered(field)).toEqual(["finance", "people"]));
    expect(screen.getAllByRole("option")[0]).toHaveTextContent("financeBilling API, HR");
    fireEvent.change(field, { target: { value: "fnance" } });
    expect(screen.getByRole("option")).toHaveTextContent("No project has this group");
  });

  it("groups: the organisation's, any other as typed with a warning, and what a field adds", async () => {
    wrap(
      <>
        <GroupPicker org="acme" aria-label="Approver" value="" onChange={vi.fn()} />
        <GroupsPicker org="acme" aria-label="Audience" value={[]} onChange={vi.fn()} extra={[{ value: "@members", label: "All members" }]} />
      </>,
    );
    const approver = screen.getByLabelText("Approver");
    fireEvent.click(approver);
    await waitFor(() => expect(offered(approver)).toEqual(["release-captains"]));
    fireEvent.change(approver, { target: { value: "{project}-leads" } });
    expect(screen.getByRole("option")).toHaveTextContent("Not a group of the organisation");
    fireEvent.blur(approver);
    const audience = screen.getByLabelText("Audience");
    fireEvent.click(audience);
    expect(offered(audience)).toEqual(["@members", "release-captains"]);
  });

  it("a list that cannot be read says so, and a group is still typed", async () => {
    vi.mocked(api.orgGroups).mockRejectedValue(new Error("403"));
    const change = vi.fn();
    wrap(<GroupPicker org="acme" aria-label="Approver" value="" onChange={change} />);
    fireEvent.click(screen.getByLabelText("Approver"));
    expect(await screen.findByText("The list could not be read.")).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("Approver"), { target: { value: "ops" } });
    expect(change).toHaveBeenCalledWith("ops");
  });

  it("people: searched on the server, each once, by name; who is already in is left out", async () => {
    const change = vi.fn();
    wrap(<MemberPicker org="acme" by="user_id" except={["u2"]} aria-label="Person" value="" onChange={change} />);
    const field = screen.getByLabelText("Person");
    fireEvent.change(field, { target: { value: "mart" } });
    await waitFor(() => expect(api.members).toHaveBeenCalledWith("acme", { q: "mart", limit: 200 }));
    await waitFor(() => expect(offered(field)).toEqual(["u1"]));
    expect(screen.getByRole("option")).toHaveTextContent("Léa Martinlea@acme.dev");
    expect(screen.getByText(/type to narrow the list/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("option"));
    expect(change).toHaveBeenCalledWith("u1");
  });

  it("addresses: a member's is suggested, any other is kept as typed", async () => {
    const change = vi.fn();
    wrap(<EmailsPicker org="acme" aria-label="E-mails" value={[]} onChange={change} />);
    const field = screen.getByLabelText("E-mails");
    await pick(field, "lea@acme.dev");
    expect(change).toHaveBeenCalledWith(["lea@acme.dev"]);
    fireEvent.change(field, { target: { value: "ops-list@acme.dev," } });
    expect(change).toHaveBeenLastCalledWith(["ops-list@acme.dev"]);
  });
});
