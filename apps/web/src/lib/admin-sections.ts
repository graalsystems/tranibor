// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery } from "@tanstack/react-query";
import { useCallback } from "react";
import { api } from "@/lib/api";
import { useMessages } from "@/lib/i18n";
import type { AdminSection } from "@/lib/types";

/** The keys of a manifest, and of the JSON Schemas in its blocks, whose text a person reads. */
const READ_BY_A_PERSON = new Set(["title", "description", "label", "confirm", "x-help"]);

/**
 * A section in the reader's language (S95-18, ADR 0032): each text a person reads is looked up in the `texts` the
 * section carries for `locale`, and one without an entry stays as written. Only texts move: a path, a key, a
 * constant or a default is what the extension's routes expect. A property NAMED `title` holds a schema, not a
 * text, so it is walked like any other. `excludes` names other forms by their title, so it follows the titles.
 */
export function inTheReadersLanguage(section: AdminSection, locale: string): AdminSection {
  const texts = (section.texts as Record<string, Record<string, string>> | undefined)?.[locale];
  if (!texts) return section;
  const said = (text: string) => (Object.hasOwn(texts, text) ? texts[text]! : text);
  const walk = (node: unknown): unknown => {
    if (Array.isArray(node)) return node.map(walk);
    if (node === null || typeof node !== "object") return node;
    return Object.fromEntries(
      Object.entries(node).map(([key, value]) => {
        if (typeof value === "string") return [key, READ_BY_A_PERSON.has(key) ? said(value) : value];
        if (key === "excludes" && Array.isArray(value)) return [key, value.map((title) => said(String(title)))];
        return [key, walk(value)];
      }),
    );
  };
  return walk({ ...section, texts: undefined }) as AdminSection;
}

/** The sections the extensions declare that the person may see, in their language: one query for every reader. */
export function useAdminSections(org: string, options: { retry?: boolean; enabled?: boolean } = {}) {
  const { locale } = useMessages();
  const select = useCallback(
    (sections: AdminSection[]) => sections.map((section) => inTheReadersLanguage(section, locale)),
    [locale],
  );
  return useQuery({ queryKey: ["admin-sections", org], queryFn: () => api.adminSections(org), select, ...options });
}
