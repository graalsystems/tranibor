// SPDX-License-Identifier: Apache-2.0
import { describe, expect, it } from "vitest";
import {
  buildSchema,
  declaredArguments,
  readChoices,
  readLimits,
  type Choices,
} from "@/lib/grant-limits";

const declared = declaredArguments(
  ["card", "count", "amount", "archived", "status", "page", "filter", "note"],
  {
    properties: {
      card: { type: "string", description: "the card" },
      count: { type: "integer" },
      amount: { type: "number" },
      archived: { type: "boolean" },
      status: { type: "string", enum: ["open", "closed", "lost"] },
      page: { anyOf: [{ type: "integer" }, { type: "null" }] },
      filter: { type: "object" },
    },
  },
);

/** The choices, what they are written as, and that reading it back gives them again. */
function roundTrip(choices: Choices, schema: Record<string, unknown>) {
  expect(buildSchema(choices, declared)).toEqual({ ok: true, schema });
  expect(readChoices(schema, declared)).toEqual(choices);
}

describe("the limits of a granted read (S108-08)", () => {
  it("types each declared argument from the input schema", () => {
    expect(declared.map((a) => a.kind)).toEqual([
      "string",
      "integer",
      "number",
      "boolean",
      "string",
      "integer",
      "other",
      "other",
    ]);
    expect(declared[4]!.choices).toEqual(["open", "closed", "lost"]);
    expect(declared[0]!.description).toBe("the card");
    expect(declaredArguments(["a"], null)[0]!.kind).toBe("other");
  });

  it("writes every limited argument as required, and reads it back", () => {
    roundTrip(
      { card: { mode: "values", text: "C-1" } },
      { properties: { card: { const: "C-1" } }, required: ["card"] },
    );
    roundTrip(
      { card: { mode: "values", text: "C-1\nC-2" } },
      { properties: { card: { enum: ["C-1", "C-2"] } }, required: ["card"] },
    );
    roundTrip(
      { count: { mode: "values", text: "3\n4" } },
      { properties: { count: { enum: [3, 4] } }, required: ["count"] },
    );
    roundTrip(
      { amount: { mode: "values", text: "1.5" } },
      { properties: { amount: { const: 1.5 } }, required: ["amount"] },
    );
    roundTrip(
      { archived: { mode: "is", value: false } },
      { properties: { archived: { const: false } }, required: ["archived"] },
    );
    roundTrip(
      { status: { mode: "choices", picked: ["open", "lost"] } },
      {
        properties: { status: { enum: ["open", "lost"] } },
        required: ["status"],
      },
    );
    // A range names its type: `minimum` says nothing of a string, which would pass it.
    roundTrip(
      { count: { mode: "range", min: "1", max: "10" } },
      {
        properties: { count: { type: "integer", minimum: 1, maximum: 10 } },
        required: ["count"],
      },
    );
    roundTrip(
      { amount: { mode: "range", min: "", max: "-2.5" } },
      {
        properties: { amount: { type: "number", maximum: -2.5 } },
        required: ["amount"],
      },
    );
    roundTrip(
      {
        card: { mode: "values", text: "C-1" },
        page: { mode: "range", min: "2", max: "" },
      },
      {
        properties: {
          card: { const: "C-1" },
          page: { type: "integer", minimum: 2 },
        },
        required: ["card", "page"],
      },
    );
  });

  it("limits nothing when nothing is chosen", () => {
    expect(buildSchema({ card: { mode: "none" } }, declared)).toEqual({
      ok: true,
      schema: null,
    });
    expect(readChoices(null, declared)).toEqual({});
    expect(readLimits({})).toEqual([]);
  });

  it.each([
    ["card", { mode: "values", text: " \n " }, "noValue"],
    ["status", { mode: "choices", picked: [] }, "noValue"],
    ["count", { mode: "range", min: "", max: "" }, "noValue"],
    ["count", { mode: "values", text: "1.5" }, "notInteger"],
    ["count", { mode: "values", text: "9007199254740993" }, "notInteger"],
    ["count", { mode: "range", min: "0x10", max: "" }, "notNumber"],
    ["amount", { mode: "range", min: "1", max: "1,5" }, "notNumber"],
    ["amount", { mode: "range", min: "5", max: "1" }, "emptyRange"],
  ] as const)(
    "refuses an unfinished %s limit rather than dropping it (%j)",
    (argument, choice, problem) => {
      const choices = { [argument]: choice } as unknown as Choices;
      expect(buildSchema(choices, declared)).toEqual({
        ok: false,
        argument,
        problem,
      });
    },
  );

  const card = (property: unknown) => ({
    properties: { card: property },
    required: ["card"],
  });

  it.each([
    [
      "a limited argument that may be left out",
      { properties: { card: { const: "1" } } },
    ],
    ["a required argument with no limit", { required: ["card"] }],
    [
      "a required name beyond the limited ones",
      { properties: { card: { const: "1" } }, required: ["card", "count"] },
    ],
    [
      "another top keyword",
      { ...card({ const: "1" }), additionalProperties: false },
    ],
    ["a combinator", { anyOf: [card({ const: "1" })] }],
    ["another keyword on the argument", card({ const: "1", maxLength: 1 })],
    ["a pattern", card({ pattern: "^C" })],
    [
      "a type that contradicts the value",
      card({ type: "integer", const: "1" }),
    ],
    ["mixed values", card({ enum: ["1", 1] })],
    ["a null value", card({ const: null })],
    [
      "a range with no type",
      { properties: { count: { minimum: 1 } }, required: ["count"] },
    ],
  ])("does not express %s", (_, schema) => {
    expect(readLimits(schema)).toBeNull();
    expect(readChoices(schema, declared)).toBeNull();
  });

  it.each([
    [
      "an argument the operation does not declare",
      { properties: { other: { const: 1 } }, required: ["other"] },
    ],
    ["a value of another type than declared", card({ const: 1 })],
    ["a value the field would trim", card({ const: " C-1" })],
    ["a value of two lines", card({ const: "a\nb" })],
    [
      "a value outside the enum",
      { properties: { status: { const: "won" } }, required: ["status"] },
    ],
    [
      "a number range on an integer",
      {
        properties: { count: { type: "number", minimum: 1 } },
        required: ["count"],
      },
    ],
    [
      "two booleans",
      {
        properties: { archived: { enum: [true, false] } },
        required: ["archived"],
      },
    ],
    [
      "an argument with no field",
      { properties: { filter: { const: "x" } }, required: ["filter"] },
    ],
  ])("keeps out of the fields %s", (_, schema) => {
    expect(readLimits(schema)).not.toBeNull();
    expect(readChoices(schema, declared)).toBeNull();
  });
});
