import { describe, expect, it } from "vitest";
import { conditionOf, problemOf, sameJson, schemaOf, TESTS, type Condition } from "@/lib/approval-condition";
import fixture from "./fixtures/approval-conditions.json";

/** S56-07 (ADR 0250): the form's sentences and the schemas stored for them, the same the API's evaluator is played on. */
const cases = fixture.cases as unknown as { name: string; condition: Condition; schema: Record<string, unknown> }[];

describe("an approval condition written as rules", () => {
  it.each(cases)("$name: writes its schema, and reads it back", ({ condition, schema }) => {
    expect(schemaOf(condition)).toEqual(schema);
    expect(conditionOf(schema)).toEqual(condition);
  });

  it("the fixture holds every test the form offers", () => {
    expect(new Set(cases.flatMap((c) => c.condition.rules.map((r) => r.test)))).toEqual(new Set(TESTS));
  });

  it.each([
    ["nothing", {}],
    ["a keyword more", { properties: { amount: { minimum: 5, maximum: 9 } } }],
    ["a required beside it, which frees a call that omits it", { properties: { amount: { minimum: 5 } }, required: ["amount"] }],
    ["two arguments in one schema", { properties: { a: { const: "x" }, b: { const: "y" } } }],
    ["a pattern that is a real expression", { properties: { app: { pattern: "^(prod|live)-" } } }],
    ["an anchored pattern", { properties: { app: { pattern: "^prod$" } } }],
    ["a number listed without its text", { properties: { level: { enum: [5, 6] } } }],
    ["the ADR's payment, written as not free", { not: { properties: { amount: { type: "number", maximum: 1000 } }, required: ["amount"] } }],
    ["both combinators", { anyOf: [{ required: ["a"] }, { required: ["b"] }], allOf: [{ required: ["c"] }] }],
    ["something nested", { anyOf: [{ required: ["a"] }, { allOf: [{ required: ["b"] }, { required: ["c"] }] }] }],
  ])("%s is not put in words", (_, schema) => {
    expect(conditionOf(schema)).toBeNull();
  });

  it("says what is missing or wrong in a rule", () => {
    const rule = { argument: "amount", test: "at_least" as const, values: ["1000"] };
    expect(problemOf(rule)).toBeNull();
    expect(problemOf(rule, ["amount", "to"])).toBeNull();
    expect(problemOf(rule, [])).toBeNull(); // arguments the console does not know are the API's to check
    expect(problemOf(rule, ["to"])).toBe("unknown");
    expect(problemOf({ ...rule, argument: " " })).toBe("argument");
    expect(problemOf({ ...rule, values: ["a lot"] })).toBe("number");
    expect(problemOf({ ...rule, values: [""] })).toBe("number");
    expect(problemOf({ ...rule, test: "one_of", values: [] })).toBe("values");
    expect(problemOf({ ...rule, test: "ends", values: [] })).toBe("text");
    expect(problemOf({ ...rule, test: "given", values: [] })).toBeNull();
  });

  it("compares two documents whatever the order of their keys", () => {
    expect(sameJson({ a: 1, b: [1, { c: null }] }, { b: [1, { c: null }], a: 1 })).toBe(true);
    expect(sameJson({ a: 1 }, { a: 1, b: undefined })).toBe(false);
    expect(sameJson([1, 2], [2, 1])).toBe(false);
    expect(sameJson([], {})).toBe(false);
  });
});
