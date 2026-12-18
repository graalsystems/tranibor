// SPDX-License-Identifier: Apache-2.0
import { describe, expect, it } from "vitest";
import {
  draftOf,
  messageOf,
  parseExample,
  placesRead,
  problemsOf,
  renderText,
  resolvePointer,
  ruleOf,
  sameRule,
  triggerOf,
  valuesOf,
  type TriggerConfig,
} from "@/lib/triggers";

const full: TriggerConfig = {
  name: "alert",
  title: "Fix {/title}",
  body: "Seen in {/culprit}",
  key: "/id",
  labels: ["bug", "{/level}"],
  fields: { ticket: "/issue_key" },
  workflow: "ship",
  when: { "/level": ["error", "fatal"], "/active": "true" },
  auth: "signature",
  responsible: "ada@example.org",
};

describe("a trigger read into its form and written back (S56-06)", () => {
  it("loses nothing on the way, whichever kind it is", () => {
    const chat: TriggerConfig = { name: "chat", title: "{/text}", connector: "slack-main" };
    for (const trigger of [full, chat, { name: "bare", title: "x" }])
      expect(triggerOf(draftOf(trigger), trigger)).toEqual(trigger);
  });

  it("drops what a chat connector's trigger may not have", () => {
    expect(triggerOf({ ...draftOf(full), connector: "slack-main" }, full)).not.toHaveProperty("auth");
    expect(triggerOf({ ...draftOf(full), connector: "slack-main" }, full)).not.toHaveProperty("responsible");
  });

  it("finds what the API would refuse, and nothing in a good trigger", () => {
    expect(problemsOf(draftOf(full), ["other"])).toEqual({});
    const bad = {
      ...draftOf(full),
      name: "Bad Name",
      title: "{/a~2}",
      body: "x".repeat(2001),
      key: "/a~",
      labels: Array.from({ length: 21 }, (_, i) => `l${i}`),
      fields: [{ name: "ticket", pointer: "" }],
      when: [{ pointer: "/level", values: [] }],
      responsible: "nobody",
    };
    expect(Object.keys(problemsOf(bad, [])).sort()).toEqual(
      ["body", "fields", "key", "labels", "name", "responsible", "title", "when"].sort(),
    );
    const doubled = {
      ...draftOf(full),
      fields: [{ name: "a", pointer: "/x" }, { name: "a", pointer: "/y" }],
      when: [{ pointer: "/l", values: ["1"] }, { pointer: "l", values: ["2"] }],
    };
    expect(Object.keys(problemsOf(doubled, []))).toEqual(["fields", "when"]);
  });
});

describe("an example of the sender's message", () => {
  const example = { issue: { id: 7, "a/b": "slash", tags: ["x", "y"] }, done: false, none: null };

  it("offers each value with its place, and each place reads its value back", () => {
    const values = valuesOf(example);
    expect(values.map((v) => v.pointer)).toEqual([
      "/issue/id", "/issue/a~1b", "/issue/tags/0", "/issue/tags/1", "/done", "/none",
    ]);
    expect(resolvePointer("/issue/a~1b", example)).toBe("slash");
    expect(renderText("{/issue/id} {/done} {/none}{/absent} {/issue/tags}", example)).toBe('7 false  ["x","y"]');
  });

  it("is a JSON object and nothing else", () => {
    expect(parseExample('{"a": 1}')).toEqual({ a: 1 });
    for (const text of ["[1]", "null", "3", "{"]) expect(parseExample(text)).toBeNull();
  });
});

describe("a try by hand", () => {
  it("asks for every place read, once, and writes the message that holds them", () => {
    expect(placesRead({ ...full, body: "{/title} {/where/site}" })).toEqual([
      "/id", "/title", "/where/site", "/level", "/issue_key", "/active",
    ]);
    const message = messageOf({ "/id": "1", "/where/site": "Lyon", "/where/a~1b": 2, "/__proto__/x": "y" });
    expect(message.where).toEqual({ site: "Lyon", "a/b": 2 });
    expect(({} as Record<string, unknown>).x).toBeUndefined();
  });
});

describe("a start rule", () => {
  it("has at least one condition, and is recognised whatever the API filled in", () => {
    const none = { item_type: " ", states: [], labels_all: [], labels_any: [] };
    expect(ruleOf(none)).toBeNull();
    expect(ruleOf({ ...none, states: ["New"] })).toEqual({ states: ["New"] });
    expect(sameRule({ states: ["New"] }, { ...none, item_type: null, states: ["New"] })).toBe(true);
    expect(sameRule({ states: ["New"] }, { labels_all: ["New"] })).toBe(false);
  });
});
