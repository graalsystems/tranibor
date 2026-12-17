import { act, fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { AddToMemory, profileInForce } from "@/components/assistants/memory-add";

describe("a profile written by a person (S56-07)", () => {
  it("starts from the one in force, and saves it whole", async () => {
    const onAdd = vi.fn().mockResolvedValue({});
    render(<AddToMemory kind="profile" profile={{ tone: "brief", markets: ["Paris", "London"] }} onAdd={onAdd} />);
    expect(screen.getByText(/it replaces the one in force/)).toBeInTheDocument();
    fireEvent.change(screen.getByRole("textbox", { name: "Value of tone" }), { target: { value: "detailed" } });
    await act(async () => fireEvent.click(screen.getByRole("button", { name: "Save the profile" })));
    expect(onAdd).toHaveBeenCalledWith({ action: "add", document: { tone: "detailed", markets: ["Paris", "London"] } }, undefined);
  });

  it("a first one starts empty, is not sent without an entry, and shows the API's refusal", async () => {
    const onAdd = vi.fn().mockRejectedValue(new Error("the profile does not respect its schema"));
    render(<AddToMemory kind="profile" askSubject onAdd={onAdd} />);
    const add = screen.getByRole("button", { name: "Add" });
    expect(add).toBeDisabled();
    fireEvent.change(screen.getByRole("textbox", { name: "Name of row 1" }), { target: { value: "tone" } });
    fireEvent.change(screen.getByRole("textbox", { name: "Value of tone" }), { target: { value: "brief" } });
    fireEvent.change(screen.getByLabelText("Subject key"), { target: { value: "FR001" } });
    await act(async () => fireEvent.click(add));
    expect(onAdd).toHaveBeenCalledWith({ action: "add", document: { tone: "brief" } }, "FR001");
    expect(screen.getByText("the profile does not respect its schema")).toBeInTheDocument();
    expect(screen.getByRole("textbox", { name: "Value of tone" })).toHaveValue("brief");
  });

  it("the profile in force is the active version", () => {
    const version = (n: number, status: string) => ({ version: n, status, document: {} });
    expect(profileInForce([version(3, "proposed"), version(2, "active"), version(1, "superseded")])?.version).toBe(2);
    expect(profileInForce(undefined)).toBeUndefined();
  });
});
