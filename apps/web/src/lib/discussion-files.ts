// SPDX-License-Identifier: Apache-2.0
/**
 * The files a person gives to a discussion (S63-69, ADR 0237): what the API takes, and the courtesy of
 * saying no at the drop, before any byte leaves the browser. The API stays the judge of every limit
 * (`knowledge/formats.py` checks the bytes, `services/discussion_files.py` the sizes and the count).
 */

/** At most this many bytes in one file (10 MiB, ADR 0237 §1). */
export const MAX_FILE_BYTES = 10 * 1024 * 1024;
/** At most this many files in one discussion (ADR 0237 §1). */
export const MAX_FILES = 20;
/**
 * The extensions the API reads (`knowledge.formats.FORMATS`); `tests/web/test_discussion_file_types.py`
 * fails when this list and the API's drift apart. No images: the assistant reads text only.
 */
export const DISCUSSION_EXTENSIONS = [
  "docx",
  "pptx",
  "xlsx",
  "pdf",
  "md",
  "markdown",
  "txt",
  "html",
  "htm",
  "yaml",
  "yml",
  "json",
  "toml",
] as const;

/** `accept` for a file input. */
export const DISCUSSION_ACCEPT = DISCUSSION_EXTENSIONS.map((e) => `.${e}`).join(",");

/** What a chip says about its file. `reading`: the bytes are sent, the server converts and indexes them. */
export type FileState = "uploading" | "reading" | "ready" | "failed";

export interface FileChip {
  /** Local key, until the server gives the file an id. */
  key: string;
  file: File;
  state: FileState;
  /** The server's id, once it has stored the file (a `failed` one has it too, a refused upload does not). */
  id?: string;
  /** Why it failed, as a catalogue cause (the server's or an exception's own words are not shown). */
  error?: "upload" | "read";
}

/** A refusal at the drop: the catalogue key and its values, so the message is worded in the person's language. */
export type Refusal = { key: "ask.refuseType" | "ask.refuseSize" | "ask.refuseCount"; values: Record<string, string | number> };

export function extensionOf(name: string): string {
  const dot = name.lastIndexOf(".");
  return dot < 0 ? "" : name.slice(dot + 1).toLowerCase();
}

/** Why this file is not even tried, or null. `held` is how many files the discussion already has, chips included. */
export function refusalAtDrop(file: Pick<File, "name" | "size">, held: number): Refusal | null {
  const name = file.name;
  if (!(DISCUSSION_EXTENSIONS as readonly string[]).includes(extensionOf(name))) {
    return { key: "ask.refuseType", values: { name, types: DISCUSSION_EXTENSIONS.slice(0, 7).join(", ") } };
  }
  if (file.size > MAX_FILE_BYTES) return { key: "ask.refuseSize", values: { name, max: MAX_FILE_BYTES / 1048576 } };
  if (held >= MAX_FILES) return { key: "ask.refuseCount", values: { name, max: MAX_FILES } };
  return null;
}
