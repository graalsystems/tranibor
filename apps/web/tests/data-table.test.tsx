import { act, fireEvent, render, screen, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import {
  DataTable,
  matchRows,
  sortRows,
  type DataColumn,
} from "@/components/data-table";

/** The console's list (ADR 0265): search, pages, sort, ticks with bulk gestures, Create, row links. */
const push = vi.hoisted(() => vi.fn());
vi.mock("next/navigation", () => ({
  useRouter: () => ({ push, replace: vi.fn() }),
  usePathname: () => "/x",
}));

interface Row {
  id: string;
  name: string;
  size?: number;
}

const rows: Row[] = Array.from({ length: 30 }, (_, i) => ({
  id: `r${i}`,
  name: i % 2 ? `odd ${i}` : `even ${i}`,
  size: i,
}));

const columns: DataColumn<Row>[] = [
  { key: "name", header: "Name", cell: (r) => r.name, sortValue: (r) => r.name },
  { key: "size", header: "Size", cell: (r) => String(r.size), sortValue: (r) => r.size },
];

function table(over: Partial<Parameters<typeof DataTable<Row>>[0]> = {}) {
  return render(
    <DataTable
      rows={rows}
      columns={columns}
      rowKey={(r) => r.id}
      searchText={(r) => r.name}
      rowHref={(r) => `/rows/${r.id}`}
      pageSize={10}
      caption="Rows"
      {...over}
    />,
  );
}

function nth<T>(items: T[], index: number): T {
  const item = items[index];
  if (item === undefined) throw new Error(`no item ${index}`);
  return item;
}

const bodyRows = () => within(nth(screen.getAllByRole("rowgroup"), 1)).getAllByRole("row");

beforeEach(() => push.mockClear());

describe("matchRows and sortRows", () => {
  it("keeps the rows holding every word, in any case", () => {
    expect(matchRows(rows, "ODD 1", (r) => r.name).map((r) => r.id)).toEqual(
      ["r1", "r11", "r13", "r15", "r17", "r19", "r21"],
    );
    expect(matchRows(rows, "  ", (r) => r.name)).toHaveLength(30);
  });

  it("sorts numbers as numbers and puts an absent value last both ways", () => {
    const some: Row[] = [{ id: "a", name: "a", size: 10 }, { id: "b", name: "b" }, { id: "c", name: "c", size: 9 }];
    expect(sortRows(some, (r) => r.size, "asc").map((r) => r.id)).toEqual(["c", "a", "b"]);
    expect(sortRows(some, (r) => r.size, "desc").map((r) => r.id)).toEqual(["a", "c", "b"]);
  });
});

describe("DataTable", () => {
  it("shows one page at a time and moves between pages", () => {
    table();
    expect(bodyRows()).toHaveLength(10);
    expect(screen.getByText("1–10 of 30")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Next" }));
    expect(screen.getByText("11–20 of 30")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "even 10" })).toBeInTheDocument();
  });

  it("searches, back on the first page, and says when nothing matches", () => {
    table();
    fireEvent.click(screen.getByRole("button", { name: "Next" }));
    fireEvent.change(screen.getByLabelText("Search"), { target: { value: "odd 2" } });
    expect(screen.getByText("1–5 of 5")).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("Search"), { target: { value: "nothing" } });
    expect(screen.getByText("No row matches this search.")).toBeInTheDocument();
  });

  it("sorts on a header click, then the other way", () => {
    table();
    fireEvent.click(screen.getByRole("button", { name: "Size" }));
    fireEvent.click(screen.getByRole("button", { name: /Size/ }));
    expect(within(nth(bodyRows(), 0)).getByText("29")).toBeInTheDocument();
  });

  it("opens a row's page on a click outside its controls", () => {
    table();
    fireEvent.click(within(nth(bodyRows(), 0)).getByText("0"));
    expect(push).toHaveBeenCalledWith("/rows/r0");
  });

  it("runs a bulk gesture on the ticked rows only, then clears the ticks", async () => {
    const run = vi.fn();
    table({ bulkActions: [{ key: "del", label: "Delete", tone: "danger", run }] });
    const remove = screen.getByRole("button", { name: "Delete" });
    expect(remove).toBeDisabled();
    const boxes = screen.getAllByRole("checkbox", { name: "Select this row" });
    fireEvent.click(nth(boxes, 0));
    fireEvent.click(nth(boxes, 2));
    expect(screen.getByText("2 selected")).toBeInTheDocument();
    fireEvent.click(remove);
    await vi.waitFor(() => expect(run).toHaveBeenCalledTimes(1));
    expect(nth(run.mock.calls, 0)[0].map((r: Row) => r.id)).toEqual(["r0", "r2"]);
    await vi.waitFor(() => expect(screen.queryByText("2 selected")).not.toBeInTheDocument());
    expect(push).not.toHaveBeenCalled();
  });

  it("keeps a tick placed while a gesture runs, and unticks only the rows it acted on (#2909)", async () => {
    let finish: () => void = () => undefined;
    const run = vi.fn(() => new Promise<void>((resolve) => (finish = resolve)));
    const confirmed = vi.fn(() => new Promise<void>((resolve) => (finish = resolve)));
    table({
      bulkActions: [
        { key: "pin", label: "Pin", run },
        { key: "del", label: "Delete", tone: "danger", run: confirmed, confirm: () => "Delete them?" },
      ],
    });
    const boxes = () => screen.getAllByRole("checkbox", { name: "Select this row" });
    fireEvent.click(nth(boxes(), 0));
    fireEvent.click(screen.getByRole("button", { name: "Pin" }));
    await vi.waitFor(() => expect(run).toHaveBeenCalledTimes(1));
    // The refreshed rows show before the gesture resolves: the person ticks the next row meanwhile.
    fireEvent.click(nth(boxes(), 3));
    await act(async () => finish());
    expect(nth(boxes(), 0)).not.toBeChecked();
    expect(nth(boxes(), 3)).toBeChecked();
    expect(screen.getByText("1 selected")).toBeInTheDocument();

    // The same after a confirmed gesture.
    fireEvent.click(screen.getByRole("button", { name: "Delete" }));
    fireEvent.click(within(screen.getByTestId("confirmation")).getByRole("button", { name: "Delete" }));
    await vi.waitFor(() => expect(confirmed).toHaveBeenCalledTimes(1));
    fireEvent.click(nth(boxes(), 5));
    await act(async () => finish());
    expect(nth(boxes(), 3)).not.toBeChecked();
    expect(nth(boxes(), 5)).toBeChecked();
  });

  it("asks before a destructive bulk gesture, runs it on confirm, and keeps the ticks on cancel", async () => {
    const run = vi.fn().mockRejectedValueOnce(new Error("refused by the API")).mockResolvedValue(undefined);
    table({
      bulkActions: [
        { key: "del", label: "Delete", tone: "danger", run, confirm: (rows) => `Delete ${rows.length} rows?` },
      ],
    });
    fireEvent.click(nth(screen.getAllByRole("checkbox", { name: "Select this row" }), 1));
    fireEvent.click(screen.getByRole("button", { name: "Delete" }));
    expect(screen.getByText("Delete 1 rows?")).toBeInTheDocument();
    expect(run).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(screen.queryByText("Delete 1 rows?")).not.toBeInTheDocument();
    expect(screen.getByText("1 selected")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Delete" }));
    const confirmation = screen.getByTestId("confirmation");
    fireEvent.click(within(confirmation).getByRole("button", { name: "Delete" }));
    expect(await screen.findByText("refused by the API")).toBeInTheDocument();
    fireEvent.click(within(screen.getByTestId("confirmation")).getByRole("button", { name: "Delete" }));
    await vi.waitFor(() => expect(screen.queryByTestId("confirmation")).not.toBeInTheDocument());
    expect(run).toHaveBeenCalledTimes(2);
    expect(nth(run.mock.calls, 1)[0].map((r: Row) => r.id)).toEqual(["r1"]);
    expect(screen.queryByText("1 selected")).not.toBeInTheDocument();
  });

  it("ticks the whole page from the header", () => {
    table({ bulkActions: [{ key: "x", label: "Revoke", run: vi.fn() }] });
    fireEvent.click(screen.getByRole("checkbox", { name: "Select every row of this page" }));
    expect(screen.getByText("10 selected")).toBeInTheDocument();
  });

  it("links Create to its own page and says when the list is empty", () => {
    table({ rows: [], createHref: "/rows/new", createLabel: "New row", empty: "No rows yet." });
    expect(screen.getByRole("link", { name: "New row" })).toHaveAttribute("href", "/rows/new");
    expect(screen.getByText("No rows yet.")).toBeInTheDocument();
  });

  it("names the table and each row for the page's tests when asked", () => {
    table({ testId: "rows", rowTestId: (r) => `row-${r.id}` });
    expect(screen.getByTestId("rows").tagName).toBe("TABLE");
    expect(screen.getByTestId("row-r0")).toHaveTextContent("even 0");
    expect(screen.queryByTestId("row-r10")).toBeNull();
  });

  it("asks the server for its next page from the last loaded one, and says the total is open", () => {
    const load = vi.fn();
    const { rerender } = table({ rows: rows.slice(0, 20), more: { hasMore: true, load } });
    expect(screen.getByText("1–10 of 20+")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Next" }));
    expect(load).not.toHaveBeenCalled();
    expect(screen.getByText("Page 2 of 2+")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Next" }));
    expect(load).toHaveBeenCalledTimes(1);
    rerender(
      <DataTable
        rows={rows}
        columns={columns}
        rowKey={(r) => r.id}
        searchText={(r) => r.name}
        pageSize={10}
        more={{ hasMore: false, load }}
      />,
    );
    expect(screen.getByText("21–30 of 30")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Next" })).toBeDisabled();
  });

  it("says a search covers only the rows loaded while the server holds more", () => {
    table({ rows: rows.slice(0, 5), more: { hasMore: true, load: vi.fn() } });
    expect(screen.queryByTestId("search-loaded-only")).not.toBeInTheDocument();
    fireEvent.change(screen.getByRole("searchbox"), { target: { value: "odd" } });
    expect(screen.getByTestId("search-loaded-only")).toHaveTextContent("5 rows loaded");
  });

  it("leaves a row its href answers nothing for unlinked and inert", () => {
    table({ rowHref: (r) => (r.id === "r0" ? null : `/rows/${r.id}`) });
    expect(screen.queryByRole("link", { name: "even 0" })).toBeNull();
    fireEvent.click(within(nth(bodyRows(), 0)).getByText("0"));
    expect(push).not.toHaveBeenCalled();
    expect(screen.getByRole("link", { name: "odd 1" })).toHaveAttribute("href", "/rows/r1");
  });

  it("asks the reason a gesture needs, and hands it to the gesture", async () => {
    const run = vi.fn().mockResolvedValue(undefined);
    table({
      bulkActions: [
        {
          key: "stop",
          label: "Stop",
          tone: "danger",
          run,
          confirm: (rows) => `Stop ${rows.length}?`,
          reason: { label: "Why", required: true },
        },
      ],
    });
    fireEvent.click(nth(screen.getAllByRole("checkbox", { name: "Select this row" }), 0));
    fireEvent.click(screen.getByRole("button", { name: "Stop" }));
    const confirmation = screen.getByTestId("confirmation");
    const stop = within(confirmation).getByRole("button", { name: "Stop" });
    expect(stop).toBeDisabled();
    fireEvent.change(within(confirmation).getByLabelText(/Why/), { target: { value: "wrong ticket" } });
    fireEvent.click(stop);
    await vi.waitFor(() => expect(run).toHaveBeenCalledTimes(1));
    expect(nth(run.mock.calls, 0)[1]).toBe("wrong ticket");
  });

  it("names its pages after its table, so two lists on one page keep distinct landmarks", () => {
    table();
    expect(screen.getByRole("navigation", { name: "Pages of Rows" })).toBeInTheDocument();
  });

  it("says the verb of the selection on the confirm button, and gives the focus back on Escape", async () => {
    const run = vi.fn();
    table({
      bulkActions: [
        {
          key: "del",
          label: "Delete",
          tone: "danger",
          confirm: (picked) => `Delete ${picked.length}?`,
          confirmLabel: (picked) => `Delete ${picked.length} rows`,
          run,
        },
      ],
    });
    fireEvent.click(nth(screen.getAllByRole("checkbox", { name: "Select this row" }), 0));
    fireEvent.click(nth(screen.getAllByRole("checkbox", { name: "Select this row" }), 1));
    const opener = screen.getByRole("button", { name: "Delete" });
    fireEvent.click(opener);
    const confirmation = screen.getByTestId("confirmation");
    const confirm = within(confirmation).getByRole("button", { name: "Delete 2 rows" });
    expect(confirm).toHaveFocus();
    fireEvent.keyDown(confirm, { key: "Escape" });
    await vi.waitFor(() => expect(screen.queryByTestId("confirmation")).not.toBeInTheDocument());
    expect(opener).toHaveFocus();
    expect(run).not.toHaveBeenCalled();
  });
});
