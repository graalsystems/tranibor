// SPDX-License-Identifier: Apache-2.0
/**
 * What a version was made from (S95-07, ADR 0295 §10): the sources the server recorded, grouped by kind, the
 * restricted ones marked and named first, and "and N more" past the few the list shows.
 */
import { fireEvent, render, screen, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { MadeFrom, SHOWN } from "@/components/person-artifacts/made-from";

const source = (kind: string, label: string, more: Record<string, unknown> = {}) => ({ kind, ref: { name: label }, label, restricted: false, ...more }) as never;
const group = (kind: string) => screen.getByTestId(`made-from-${kind}`);
const labels = (kind: string) => within(group(kind)).getAllByRole("listitem").map((item) => item.textContent);

describe("what a version was made from", () => {
  it("names each source under its kind, in the order of the kinds, and marks the restricted ones", () => {
    render(
      <MadeFrom
        restricted
        provenance={{
          sources: [
            source("web", "example.org"),
            source("file", "notes.pdf"),
            source("knowledge", "Handbook"),
            source("connector", "crm · list_accounts"),
            source("knowledge", "Board minutes", { restricted: true }),
            source("platform", "What waits for you", { label_key: "ask.source.whats_waiting" }),
          ],
        }}
      />,
    );
    const made = screen.getByRole("region", { name: "Made from" });
    expect(within(made).getAllByRole("term").map((term) => term.textContent)).toEqual(["Knowledge bases", "Connectors", "Files", "The web", "Projects and tickets"]);
    // The restricted source comes first in its group and carries the mark; the open one does not.
    expect(labels("knowledge")).toEqual(["Board minutesRestricted", "Handbook"]);
    expect(labels("connector")).toEqual(["crm · list_accounts"]);
    expect(labels("file")).toEqual(["notes.pdf"]);
    expect(labels("web")).toEqual(["example.org"]);
    expect(labels("platform")).toEqual(["What waits for you"]);
    // The version itself is said to be restricted, with the reason.
    expect(within(made).getByText("This version was written after the discussion read restricted content.")).toBeInTheDocument();
  });

  it("does not mark a version that is not restricted", () => {
    render(<MadeFrom restricted={false} provenance={{ sources: [source("knowledge", "Handbook")] }} />);
    expect(screen.queryByText("Restricted")).not.toBeInTheDocument();
  });

  it("shows the first of a long group, says how many more there are, and names them when asked", () => {
    const many = Array.from({ length: SHOWN + 3 }, (_, index) => source("file", `file-${index + 1}.pdf`));
    // A restricted source read last is still among the first shown: nobody shares without having seen it.
    render(<MadeFrom restricted provenance={{ sources: [...many, source("file", "payroll.xlsx", { restricted: true })] }} />);
    expect(labels("file").slice(0, SHOWN)).toEqual(["payroll.xlsxRestricted", "file-1.pdf", "file-2.pdf", "file-3.pdf", "file-4.pdf"]);
    expect(screen.queryByText("file-5.pdf")).not.toBeInTheDocument();
    fireEvent.click(within(group("file")).getByRole("button", { name: "and 4 more" }));
    expect(labels("file")).toHaveLength(SHOWN + 4);
    expect(screen.getByText(`file-${SHOWN + 3}.pdf`)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /more$/ })).not.toBeInTheDocument();
  });

  it("says when the server's own record was cut, and when nothing was recorded", () => {
    const { rerender } = render(<MadeFrom restricted={false} provenance={{ sources: [source("web", "example.org")], truncated: true }} />);
    expect(screen.getByText("The discussion had read more sources than are listed here.")).toBeInTheDocument();
    rerender(<MadeFrom restricted={false} provenance={null} />);
    expect(screen.getByText("Nothing its discussion read was recorded for this version.")).toBeInTheDocument();
    expect(screen.queryByText("The discussion had read more sources than are listed here.")).not.toBeInTheDocument();
  });

  it("asks nothing of any source: it draws the record it is given", () => {
    const asked = vi.spyOn(globalThis, "fetch");
    render(<MadeFrom restricted={false} provenance={{ sources: [source("knowledge", "Handbook"), source("web", "example.org")] }} />);
    expect(asked).not.toHaveBeenCalled();
    expect(within(screen.getByTestId("made-from")).queryByRole("link")).not.toBeInTheDocument();
  });
});
