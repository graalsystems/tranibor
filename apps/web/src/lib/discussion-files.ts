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
 * fails when this list and the API's drift apart. Images are listed apart (`DISCUSSION_IMAGE_EXTENSIONS`).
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

/**
 * The images a discussion takes (S63-93, `services.discussion_images.IMAGE_EXTENSIONS`): shown to a model that
 * reads images, re-encoded by the API without their metadata. The same test keeps this list and the API's equal.
 */
export const DISCUSSION_IMAGE_EXTENSIONS = ["png", "jpg", "jpeg", "webp", "gif"] as const;

/** `accept` for a file input: the documents and the images. */
export const DISCUSSION_ACCEPT = [...DISCUSSION_EXTENSIONS, ...DISCUSSION_IMAGE_EXTENSIONS].map((e) => `.${e}`).join(",");

/** Whether a file is one of the images a discussion takes, by its name (the API checks the bytes). */
export function isImageName(name: string): boolean {
  return (DISCUSSION_IMAGE_EXTENSIONS as readonly string[]).includes(extensionOf(name));
}

/**
 * A pasted image often has no useful name (`image.png`, or none at all): it gets one that says when it was
 * pasted and keeps the type the browser reported, so the API can recognise it.
 */
export function namedPaste(file: File, now: Date = new Date()): File {
  if (!file.type.startsWith("image/")) return file;
  if (file.name && file.name !== "image.png") return file; // its own name; the drop judges its type
  const extension = file.type === "image/jpeg" ? "jpg" : file.type === "image/webp" ? "webp" : file.type === "image/gif" ? "gif" : "png";
  const stamp = now.toISOString().slice(0, 19).replace(/[-:]/g, "").replace("T", "-");
  return new File([file], `pasted-${stamp}.${extension}`, { type: file.type || "image/png" });
}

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
  /** An image's local preview (`blob:`), made with the chip and released when it is removed (S63-93). */
  preview?: string;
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
  if (!(DISCUSSION_EXTENSIONS as readonly string[]).includes(extensionOf(name)) && !isImageName(name)) {
    return { key: "ask.refuseType", values: { name, types: [...DISCUSSION_EXTENSIONS.slice(0, 5), "png", "jpg"].join(", ") } };
  }
  if (file.size > MAX_FILE_BYTES) return { key: "ask.refuseSize", values: { name, max: MAX_FILE_BYTES / 1048576 } };
  if (held >= MAX_FILES) return { key: "ask.refuseCount", values: { name, max: MAX_FILES } };
  return null;
}
