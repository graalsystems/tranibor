import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { SchemaValue } from "@/components/admin/schema-value";
import type { JsonSchema } from "@/components/schema-form";

const root: JsonSchema = { type: "object", $defs: { mode: { type: "string", format: "password" } } };
function show(prop: JsonSchema, value: unknown) {
  return render(<SchemaValue prop={prop} value={value} label="Field" root={root} />);
}

describe("a form block's value, read-only (OR-1209-identity)", () => {
  it("never shows a password, however it is declared", () => {
    show({ type: "string", format: "password" }, "hunter2");
    expect(screen.getByText("write-only")).toBeInTheDocument();
    expect(screen.queryByText("hunter2")).toBeNull();
  });

  it("follows a $ref to a password too", () => {
    show({ $ref: "#/$defs/mode" }, "hunter2");
    expect(screen.getByText("write-only")).toBeInTheDocument();
    expect(screen.queryByText("hunter2")).toBeNull();
  });

  it("shows the first line of a certificate and its length, not the certificate", () => {
    const pem = "-----BEGIN CERTIFICATE-----\nAAAA\nBBBB\n-----END CERTIFICATE-----";
    show({ type: "string", format: "multiline" }, pem);
    expect(screen.getByText("-----BEGIN CERTIFICATE-----")).toBeInTheDocument();
    expect(screen.getByText("4 lines")).toBeInTheDocument();
    expect(screen.queryByText(/AAAA/)).toBeNull();
    expect(screen.getByRole("button", { name: "Copy Field" })).toBeInTheDocument();
  });

  it("draws a mapping one row per entry, the rest behind a disclosure past eight", () => {
    const map = Object.fromEntries(Array.from({ length: 10 }, (_, i) => [`g${i}`, `r${i}`]));
    const { container } = show({ type: "object" }, map);
    expect(screen.getAllByText(/^g\d$/)).toHaveLength(10);
    expect(screen.getByText("2 more")).toBeInTheDocument();
    expect(container.querySelectorAll("details li")).toHaveLength(2);
  });

  it("draws a small mapping without a disclosure", () => {
    const { container } = show({ type: "object" }, { "eng-admins": "org-admins" });
    expect(screen.getByText("eng-admins")).toBeInTheDocument();
    expect(screen.getByText("org-admins")).toBeInTheDocument();
    expect(container.querySelector("details")).toBeNull();
  });

  it("draws a boolean as a Yes / No badge, an enum as a badge, a list as chips", () => {
    const { unmount } = show({ type: "boolean" }, true);
    expect(screen.getByText("Yes")).toBeInTheDocument();
    unmount();
    const second = show({ type: "boolean" }, false);
    expect(screen.getByText("No")).toBeInTheDocument();
    second.unmount();
    const third = show({ type: "string", enum: ["a", "b"] }, "a");
    expect(screen.getByText("a").className).toContain("rounded-pill");
    third.unmount();
    show({ type: "array" }, ["acme.com", "x.org"]);
    expect(screen.getByText("acme.com").tagName).toBe("CODE");
    expect(screen.getByText("x.org").tagName).toBe("CODE");
  });

  it("makes a URL copyable and leaves short text plain; an empty value is a dash", () => {
    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(navigator, "clipboard", { value: { writeText }, configurable: true });
    const { unmount } = show({ type: "string" }, "https://sso.example.test/realms/x");
    fireEvent.click(screen.getByRole("button", { name: "Copy Field" }));
    expect(writeText).toHaveBeenCalledWith("https://sso.example.test/realms/x");
    unmount();
    const plain = show({ type: "string" }, "short text");
    expect(plain.container.querySelector("button")).toBeNull();
    plain.unmount();
    const empty = show({ type: "string" }, "");
    expect(empty.container.textContent).toBe("—");
  });
});
