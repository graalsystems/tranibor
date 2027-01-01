// SPDX-License-Identifier: Apache-2.0
/**
 * A photo, made ready to leave a phone (S112-32). It is redrawn on a canvas, upright, at 2,000 pixels at
 * most, and saved as a JPEG: the platform takes no HEIC and no WebP, and a canvas keeps no metadata, so the
 * place where the photo was taken stays on the phone. A file the browser cannot draw leaves as it is only
 * when the platform takes its type and size, with its metadata cut out by hand.
 */

export const MAX_SIDE = 2000;
/** What an upload takes (`uploadToApp`). */
export const MAX_BYTES = 10 * 1024 * 1024;
/** Above this, a model is given the photo's path and never sees it (S112-36). */
const SEEN_BYTES = 3_500_000;
const QUALITY = 0.85;
const THUMB_SIDE = 160;

export type PreparedFile = {
  blob: Blob;
  name: string;
  /** A small picture of it, as a `data:` address; null for what the browser cannot draw. */
  thumb: string | null;
};

export class FileRefused extends Error {
  constructor(readonly reason: "type" | "size") {
    super(reason);
    this.name = "FileRefused";
  }
}

function draw(image: ImageBitmap, side: number): HTMLCanvasElement | null {
  const scale = Math.min(1, side / Math.max(image.width, image.height));
  const canvas = document.createElement("canvas");
  canvas.width = Math.max(1, Math.round(image.width * scale));
  canvas.height = Math.max(1, Math.round(image.height * scale));
  const context = canvas.getContext("2d");
  if (!context) return null;
  // A JPEG has no transparency: what was transparent would come out black.
  context.fillStyle = "#fff";
  context.fillRect(0, 0, canvas.width, canvas.height);
  context.drawImage(image, 0, 0, canvas.width, canvas.height);
  return canvas;
}

const jpeg = (canvas: HTMLCanvasElement) =>
  new Promise<Blob | null>((done) => canvas.toBlob(done, "image/jpeg", QUALITY));

/** The file redrawn, or null when this browser cannot. */
async function redrawn(file: File): Promise<PreparedFile | null> {
  let image: ImageBitmap;
  try {
    // Turned as its metadata says, before the canvas drops that metadata.
    image = await createImageBitmap(file, { imageOrientation: "from-image" });
  } catch {
    return null;
  }
  try {
    for (let side = MAX_SIDE; ; side = Math.round(side * 0.8)) {
      const canvas = draw(image, side);
      const blob = canvas && (await jpeg(canvas));
      if (!blob) return null;
      if (blob.size > SEEN_BYTES && side > 800) continue;
      const thumb = draw(image, THUMB_SIDE)?.toDataURL("image/jpeg", 0.6) ?? null;
      const name = `${file.name.replace(/\.[^.]*$/, "") || "photo"}.jpg`;
      return { blob, name, thumb };
    }
  } finally {
    image.close();
  }
}

export async function preparePhoto(file: File): Promise<PreparedFile> {
  const drawn = await redrawn(file);
  if (drawn) return drawn;
  if (!["image/jpeg", "image/png", "application/pdf"].includes(file.type))
    throw new FileRefused("type");
  if (file.size > MAX_BYTES) throw new FileRefused("size");
  if (file.type === "application/pdf")
    return { blob: file, name: file.name, thumb: null };
  const bytes = new Uint8Array(await file.arrayBuffer());
  const clean = file.type === "image/png" ? cleanPng(bytes) : cleanJpeg(bytes);
  // What cannot be read through cannot be said to be clean.
  if (!clean) throw new FileRefused("type");
  return { blob: new Blob(clean, { type: file.type }), name: file.name, thumb: null };
}

type Parts = Uint8Array<ArrayBuffer>[];

/** A PNG without the chunks that describe it: EXIF, texts, the time it was made. */
function cleanPng(bytes: Uint8Array<ArrayBuffer>): Parts | null {
  if (bytes[0] !== 0x89 || bytes[1] !== 0x50) return null;
  const view = new DataView(bytes.buffer, bytes.byteOffset);
  const parts: Parts = [bytes.subarray(0, 8)];
  for (let at = 8; at + 12 <= bytes.length; ) {
    const end = at + 12 + view.getUint32(at);
    const type = String.fromCharCode(...bytes.subarray(at + 4, at + 8));
    if (end > bytes.length) return null;
    if (!["eXIf", "tEXt", "zTXt", "iTXt", "tIME"].includes(type))
      parts.push(bytes.subarray(at, end));
    if (type === "IEND") return parts;
    at = end;
  }
  return null;
}

/**
 * A JPEG without EXIF, XMP, IPTC and comments, and without what follows its end (a phone puts a short film
 * there, with its own place). The orientation alone is written again, so that the photo stays upright.
 */
function cleanJpeg(bytes: Uint8Array<ArrayBuffer>): Parts | null {
  if (bytes[0] !== 0xff || bytes[1] !== 0xd8) return null;
  const parts: Parts = [bytes.subarray(0, 2)];
  let at = 2;
  while (at + 1 < bytes.length) {
    if (bytes[at] !== 0xff) return null;
    const marker = bytes[at + 1]!;
    if (marker === 0xd9) {
      parts.push(bytes.subarray(at, at + 2));
      return parts;
    }
    if (marker === 0xff) {
      at += 1;
      continue;
    }
    const length = (bytes[at + 2]! << 8) | bytes[at + 3]!;
    let end = at + 2 + length;
    if (length < 2 || end > bytes.length) return null;
    if (marker === 0xda) {
      // The picture's own data runs to the next marker that is neither a stuffed byte nor a restart.
      while (end + 1 < bytes.length) {
        const next = bytes[end + 1]!;
        if (bytes[end] === 0xff && next !== 0 && next !== 0xff && (next < 0xd0 || next > 0xd7))
          break;
        end += 1;
      }
    }
    if (marker === 0xe1) {
      const turned = orientation(bytes.subarray(at + 4, end));
      if (turned > 1) parts.push(orientationOnly(turned));
    } else if (marker !== 0xed && marker !== 0xfe && marker !== 0xe2) {
      parts.push(bytes.subarray(at, end));
    }
    at = end;
  }
  return null;
}

/** The orientation an EXIF segment states, or 1. */
function orientation(segment: Uint8Array): number {
  if (String.fromCharCode(...segment.subarray(0, 4)) !== "Exif") return 1;
  const tiff = segment.subarray(6);
  const view = new DataView(tiff.buffer, tiff.byteOffset, tiff.byteLength);
  try {
    const little = view.getUint16(0) === 0x4949;
    const first = view.getUint32(4, little);
    for (let i = 0; i < view.getUint16(first, little); i++) {
      const entry = first + 2 + i * 12;
      if (view.getUint16(entry, little) === 0x0112) {
        const value = view.getUint16(entry + 8, little);
        return value >= 1 && value <= 8 ? value : 1;
      }
    }
  } catch {
    // A segment cut short says nothing.
  }
  return 1;
}

const orientationOnly = (value: number) =>
  // APP1, "Exif", a big-endian TIFF header, one entry: Orientation.
  new Uint8Array([
    0xff, 0xe1, 0, 34, 0x45, 0x78, 0x69, 0x66, 0, 0, 0x4d, 0x4d, 0, 42, 0, 0, 0, 8,
    0, 1, 0x01, 0x12, 0, 3, 0, 0, 0, 1, 0, value, 0, 0, 0, 0, 0, 0,
  ]);
