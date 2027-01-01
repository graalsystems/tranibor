// SPDX-License-Identifier: Apache-2.0
/** The one-column form of the apps (S112-12): each kind of field, the order, and a label that is only text. */
import { fireEvent, render as draw, screen } from "@testing-library/react";
import { useState, type ReactElement, type ReactNode } from "react";
import { afterEach, beforeAll, describe, expect, it, vi } from "vitest";
import {
  AppFields,
  fieldDefaults,
  fieldErrors,
  fieldNames,
  type AppFieldValues,
} from "@/components/apps/fields";
import {
  AppMessagesProvider,
  loadAppMessages,
  type AppLanguage,
  type AppWords,
} from "@/lib/apps/i18n";
import { appEn } from "@/lib/apps/i18n/en";
import { fillMessage } from "@/lib/fill-message";

const SCHEMA = {
  type: "object",
  required: ["client", "count", "amount", "urgent"],
  properties: {
    urgent: { type: "boolean", title: "Urgent" },
    notes: { type: "string", title: "Notes", format: "multiline" },
    client: { type: "string", title: "Client", description: "Who it is for" },
    count: { type: "integer", title: "Rooms", minimum: 1, maximum: 9 },
    size: { type: "number", title: "Size" },
    amount: { type: "number", title: "Amount", format: "money" },
    day: { type: "string", title: "Day", format: "date" },
    kind: { type: "string", title: "Kind", enum: ["repair", "new"] },
    level: {
      type: "integer",
      title: "Level",
      oneOf: [
        { const: 1, title: "Ground floor" },
        { const: 2, title: "Upstairs" },
      ],
    },
  },
  "x-order": [
    "client",
    "notes",
    "count",
    "size",
    "amount",
    "day",
    "kind",
    "level",
    "urgent",
  ],
};

let last: AppFieldValues = {};
let language: AppLanguage = "en";

const InApp = ({ children }: { children: ReactNode }) => (
  <AppMessagesProvider language={language}>{children}</AppMessagesProvider>
);
const render = (ui: ReactElement) => draw(ui, { wrapper: InApp });

beforeAll(async () => {
  await loadAppMessages("en");
  await loadAppMessages("fr");
});

function Harness({
  schema = SCHEMA,
  initial = {},
  ...rest
}: {
  schema?: Record<string, unknown>;
  initial?: AppFieldValues;
} & Partial<React.ComponentProps<typeof AppFields>>) {
  const [values, setValues] = useState<AppFieldValues>(initial);
  return (
    <AppFields
      {...rest}
      schema={schema}
      values={values}
      onChange={(next) => {
        last = next;
        setValues(next);
      }}
    />
  );
}

const type = (label: RegExp | string, value: string) =>
  fireEvent.change(screen.getByLabelText(label), { target: { value } });

afterEach(() => {
  last = {};
  language = "en";
  vi.restoreAllMocks();
});

describe("the fields of an app's form", () => {
  it("draws them in the order `x-order` says, one under the other", () => {
    const { container } = render(<Harness />);
    expect(
      [...container.querySelectorAll("label")].map((l) =>
        l.textContent?.trim(),
      ),
    ).toEqual([
      "Client",
      "Notes",
      "Rooms",
      "Size",
      "Amount",
      "Day",
      "Kind",
      "Level",
      "Urgent",
    ]);
    expect(container.querySelector("[class*='grid-cols']")).toBeNull();
    expect(
      fieldNames({ properties: { b: {}, a: {}, c: {} }, "x-order": ["c", "x"] }),
    ).toEqual(["c", "b", "a"]);
  });

  it("uses a native field for each kind, with its label above", () => {
    render(<Harness currency="EUR" />);
    const client = screen.getByLabelText("Client");
    expect(client.tagName).toBe("INPUT");
    expect(client).toHaveAttribute("type", "text");
    expect(client).toHaveAttribute("aria-required", "true");
    expect(client).toHaveAccessibleDescription("Who it is for");
    expect(screen.getByLabelText("Notes").tagName).toBe("TEXTAREA");
    expect(screen.getByLabelText("Rooms")).toHaveAttribute(
      "inputmode",
      "numeric",
    );
    expect(screen.getByLabelText("Amount")).toHaveAttribute(
      "inputmode",
      "decimal",
    );
    expect(screen.getByText("EUR")).toBeInTheDocument();
    expect(screen.getByLabelText("Day")).toHaveAttribute("type", "date");
    expect(screen.getByLabelText("Kind").tagName).toBe("SELECT");
    expect(screen.getByLabelText("Urgent")).toHaveAttribute("type", "checkbox");
  });

  it("gives back values of the schema's types, and drops what was emptied", () => {
    render(<Harness />);
    type("Client", "Ada");
    type("Notes", "two\nlines");
    type("Rooms", "3");
    type("Day", "2026-12-28");
    type("Kind", "1");
    type("Level", "0");
    fireEvent.click(screen.getByLabelText("Urgent"));
    expect(last).toEqual({
      client: "Ada",
      notes: "two\nlines",
      count: 3,
      day: "2026-12-28",
      kind: "new",
      level: 1,
      urgent: true,
    });
    type("Client", "");
    type("Kind", "");
    expect(last).not.toHaveProperty("client");
    expect(last).not.toHaveProperty("kind");
  });

  it("reads a number as the person writes it, and keeps what they typed", () => {
    render(<Harness />);
    const size = screen.getByLabelText("Size");
    type("Size", "12.");
    expect(size).toHaveValue("12.");
    type("Size", "1,200.50");
    expect(last.size).toBe(1200.5);
    // In English a comma is not the decimal mark: "12,5" is not twelve and a half, nor 125.
    type("Size", "12,5");
    expect(last.size).toBe("12,5");
    expect(size).toHaveValue("12,5");
  });

  it("reads a decimal comma in French", () => {
    language = "fr";
    render(<Harness />);
    type("Size", "1 200,50");
    expect(last.size).toBe(1200.5);
  });

  it("shows a value that changed from outside, such as a dictation", () => {
    const { rerender } = render(
      <AppFields schema={SCHEMA} values={{ size: 1 }} onChange={() => {}} />,
    );
    rerender(
      <AppFields
        schema={SCHEMA}
        values={{ size: 2, notes: "said aloud" }}
        onChange={() => {}}
      />,
    );
    expect(screen.getByLabelText("Size")).toHaveValue("2");
    expect(screen.getByLabelText("Notes")).toHaveValue("said aloud");
  });

  it("grows the texts it is told are long, and puts what a story adds after its field", () => {
    render(
      <Harness
        long={["client"]}
        after={(name) =>
          name === "client" ? <button type="button">Dictate</button> : null
        }
      />,
    );
    const client = screen.getByLabelText("Client");
    expect(client.tagName).toBe("TEXTAREA");
    Object.defineProperty(client, "scrollHeight", { value: 140 });
    fireEvent.change(client, { target: { value: "a\nb\nc\nd\ne" } });
    expect(client.style.height).toBe("140px");
    expect(screen.getByRole("button", { name: "Dictate" })).toBeInTheDocument();
  });

  it("says each error in words, on its field", () => {
    const t: AppWords = (key, values) => fillMessage(appEn[key], values);
    const errors = fieldErrors(
      SCHEMA,
      { count: 12, size: "abc", urgent: false },
      t,
    );
    expect(errors).toEqual({
      client: "Fill in this field",
      count: "9 at most",
      size: "Enter a number",
      amount: "Fill in this field",
    });
    expect(fieldErrors(SCHEMA, { client: "A", amount: 0, urgent: false, count: 1.5 }, t)).toEqual({
      count: "Enter a whole number",
    });
    render(<Harness errors={errors} />);
    const client = screen.getByLabelText("Client");
    expect(client).toHaveAttribute("aria-invalid", "true");
    expect(client).toHaveAccessibleDescription(
      "Who it is for Fill in this field",
    );
  });

  it("starts from the schema's defaults, a required box unticked", () => {
    expect(
      fieldDefaults({
        required: ["urgent"],
        properties: {
          urgent: { type: "boolean" },
          other: { type: "boolean" },
          count: { type: "integer", default: 2 },
        },
      }),
    ).toEqual({ urgent: false, count: 2 });
  });

  it("shows a hostile label and a hostile choice as text", () => {
    const hostile = '<img src=x onerror="alert(1)">‮' + "x".repeat(400);
    const { container } = render(
      <Harness
        schema={{
          properties: {
            a: { type: "string", title: hostile, description: hostile },
            b: { type: "string", title: "B", enum: [hostile] },
          },
        }}
      />,
    );
    expect(container.querySelector("img")).toBeNull();
    const label = container.querySelector("label")!;
    expect(label.textContent).toBe(hostile);
    // Its own direction, so that it cannot reorder what is beside it, and it breaks anywhere.
    expect(label.querySelector("bdi")).not.toBeNull();
    expect(label.className).toContain("[overflow-wrap:anywhere]");
    expect(screen.getByRole("option", { name: hostile })).toBeInTheDocument();
  });
});
