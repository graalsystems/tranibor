import { fireEvent, render, screen } from "@testing-library/react";
import { useState } from "react";
import { describe, expect, it } from "vitest";
import { ObjectFields, ObjectView } from "@/components/object-fields";
import { objectOf, rowsOf, type Row } from "@/lib/object-fields";

const EVERYTHING = {
  name: "ACME\nLtd", amount: 12.5, urgent: false, labels: ["a", "b"], empty: [], nested: { a: [1, null] },
  spaced: [" a", "b"], mixed: [1, "b"], nothing: null, blank: "",
};

describe("an object written as rows (S56-07)", () => {
  it("reads any object back as it was", () => {
    expect(objectOf(rowsOf(EVERYTHING))).toEqual({ value: EVERYTHING });
    expect(objectOf([])).toEqual({ value: {} });
  });

  it("keeps the type of a text that looks like something else", () => {
    expect(objectOf(rowsOf({ a: "12", b: "true", c: "null" }))).toEqual({ value: { a: "12", b: "true", c: "null" } });
  });

  it("says what to correct, by row, and ignores a row left empty", () => {
    const row = (id: number, name: string, kind: Row["kind"], text: string): Row => ({ id, name, kind, text });
    expect(objectOf([row(1, "", "text", ""), row(2, "a", "number", "12")])).toEqual({ value: { a: 12 } });
    expect(
      objectOf([
        row(1, "", "text", "x"), row(2, "a", "number", "a lot"), row(3, "b", "json", "{"), row(4, "c", "text", ""),
        row(5, "c", "text", ""), row(6, "d", "number", " "),
      ]),
    ).toEqual({ problems: { 1: "name", 2: "number", 3: "json", 5: "twice", 6: "number" } });
  });

  it("is edited without any JSON: add, name, choose a kind, correct, remove", () => {
    let latest: Row[] = [];
    function Form() {
      const [rows, setRows] = useState(rowsOf({ to: "ACME", urgent: true }));
      latest = rows;
      return <ObjectFields label="Arguments" rows={rows} onChange={setRows} />;
    }
    render(<Form />);
    expect(screen.getByRole("group", { name: "Arguments" })).toBeInTheDocument();
    fireEvent.change(screen.getByRole("combobox", { name: "Value of urgent" }), { target: { value: "false" } });
    fireEvent.click(screen.getByRole("button", { name: "Add a row" }));
    fireEvent.change(screen.getByRole("textbox", { name: "Name of row 3" }), { target: { value: "amount" } });
    fireEvent.change(screen.getByRole("combobox", { name: "Kind of amount" }), { target: { value: "number" } });
    const amount = screen.getByRole("textbox", { name: "Value of amount" });
    expect(screen.getByText("Write a number.")).toBeInTheDocument();
    expect(amount).toHaveAccessibleDescription("Write a number.");
    fireEvent.change(amount, { target: { value: "900" } });
    expect(screen.queryByText("Write a number.")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Remove to" }));
    expect(objectOf(latest)).toEqual({ value: { urgent: false, amount: 900 } });
  });

  it("is shown as names and values", () => {
    const { rerender } = render(<ObjectView value={EVERYTHING} />);
    const view = screen.getByTestId("object-view");
    expect(view).toHaveTextContent("amount12.5");
    expect(view).toHaveTextContent("urgentNo");
    expect(view).toHaveTextContent("labelsa, b");
    expect(view).toHaveTextContent('nested{"a":[1,null]}');
    rerender(<ObjectView value={{}} />);
    expect(screen.getByText("Nothing in it.")).toBeInTheDocument();
  });
});
