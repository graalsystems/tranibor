// SPDX-License-Identifier: Apache-2.0
import { describe, expect, it } from "vitest";
import { setCurrentOrg } from "@/lib/api";
import { aboutOf, EVERYTHING, focusKey, focusOfConversation, focusOfPath, isAbout, listFilterOf, projectOfTicketPath } from "@/lib/ask-focus";

describe("the focus of a page", () => {
  it("is the ticket on a ticket page, the project on a project page, everything elsewhere", () => {
    expect(focusOfPath("/p/rec/items/REC-12")).toEqual({ kind: "work_item", ref: "REC-12" });
    expect(focusOfPath("/p/rec/items/REC-12/")).toEqual({ kind: "work_item", ref: "REC-12" });
    expect(focusOfPath("/p/rec")).toEqual({ kind: "project", ref: "rec" });
    expect(focusOfPath("/p/rec/board")).toEqual({ kind: "project", ref: "rec" });
    expect(focusOfPath("/p/my%20project")).toEqual({ kind: "project", ref: "my project" });
    expect(focusOfPath("/costs")).toEqual(EVERYTHING);
    expect(focusOfPath("/")).toEqual(EVERYTHING);
    expect(focusOfPath("/projects")).toEqual(EVERYTHING);
  });

  it("names the project of a ticket page, and nothing else", () => {
    expect(projectOfTicketPath("/p/rec/items/REC-12")).toBe("rec");
    expect(projectOfTicketPath("/p/rec")).toBeNull();
  });

  it("builds the body and the query the API takes", () => {
    expect(aboutOf(EVERYTHING)).toEqual({ kind: "organisation" });
    expect(listFilterOf(EVERYTHING)).toBeNull();
    expect(listFilterOf({ kind: "work_item", ref: "0b2f1c9e-5d3a-4c7e-8a41-6f9d2e7b1a30" })).toEqual({ scope_kind: "work_item", scope_ref: "0b2f1c9e-5d3a-4c7e-8a41-6f9d2e7b1a30" });
    expect(focusKey({ kind: "project", ref: "rec" })).toBe("project:rec");
    expect(focusKey(EVERYTHING)).toBe("organisation");
  });
});

describe("what a discussion is about", () => {
  it("matches by slug or by an alias such as the id, and never across kinds", () => {
    const about = { scope_kind: "project", scope_ref: "p-id-1" } as const;
    expect(isAbout(about, { kind: "project", ref: "rec" }, ["p-id-1"])).toBe(true);
    expect(isAbout(about, { kind: "project", ref: "rec" })).toBe(false);
    expect(isAbout(about, { kind: "work_item", ref: "p-id-1" })).toBe(false);
    expect(isAbout({ scope_kind: "organisation" }, EVERYTHING)).toBe(true);
    expect(isAbout(undefined, EVERYTHING)).toBe(true);
    expect(isAbout(about, EVERYTHING)).toBe(false);
  });

  it("reads the focus back from a discussion", () => {
    expect(focusOfConversation({ scope_kind: "work_item", scope_ref: "w1" })).toEqual({ kind: "work_item", ref: "w1" });
    expect(focusOfConversation({ scope_kind: "organisation" })).toEqual(EVERYTHING);
    expect(focusOfConversation(undefined)).toEqual(EVERYTHING);
  });
});

describe("a project is named to the API with its organisation", () => {
  it("sends org:slug in both the POST body and the GET query, a bare slug being ambiguous across organisations", () => {
    setCurrentOrg("northwind");
    expect(aboutOf({ kind: "project", ref: "rec" })).toEqual({ kind: "project", ref: "northwind:rec" });
    expect(listFilterOf({ kind: "project", ref: "rec" })).toEqual({ scope_kind: "project", scope_ref: "northwind:rec" });
    expect(aboutOf({ kind: "project", ref: "other:rec" })).toEqual({ kind: "project", ref: "other:rec" });
    expect(aboutOf({ kind: "work_item", ref: "REC-12" })).toEqual({ kind: "work_item", ref: "northwind:REC-12" });
    expect(listFilterOf({ kind: "work_item", ref: "REC-12" })).toEqual({ scope_kind: "work_item", scope_ref: "northwind:REC-12" });
    expect(aboutOf({ kind: "work_item", ref: "other:REC-12" })).toEqual({ kind: "work_item", ref: "other:REC-12" });
    const id = "0b2f1c9e-5d3a-4c7e-8a41-6f9d2e7b1a30";
    expect(aboutOf({ kind: "work_item", ref: id })).toEqual({ kind: "work_item", ref: id });
  });
});
