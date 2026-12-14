// SPDX-License-Identifier: Apache-2.0
import type { ArtifactPageRefused } from "@tranibor/contracts/api";
import type { ArtifactProvenance } from "@tranibor/contracts/schemas";

/** Why the server does not run a page (S95-15, ADR 0296 points 1 to 3). */
export type PageRefusal = NonNullable<ArtifactPageRefused["code"]>;

/** Every refusal the console words; a code it does not know is said with the server's own sentence. */
const REFUSALS: Record<PageRefusal, true> = {
  not_a_page: true,
  no_content_origin: true,
  pages_off: true,
  restricted: true,
  tainted: true,
  provenance_unknown: true,
  handed_file: true,
  too_large: true,
  no_browser_session: true,
  altered: true,
};
export const isRefusal = (code: unknown): code is PageRefusal => typeof code === "string" && Object.hasOwn(REFUSALS, code);

/** The two types the frame shows: a page a model wrote, and a diagram the platform's own page draws. */
export type PageType = "html" | "mermaid";
export const isPage = (type: string | null | undefined): type is PageType => type === "html" || type === "mermaid";
/** The file each is downloaded as (`artifact_exports`' source export). */
export const PAGE_EXTENSION: Record<PageType, string> = { html: "html", mermaid: "mmd" };

/**
 * What the frame is denied, feature by feature: the list the content host answers with
 * (`apps/api/src/tranibor_api/content/headers.py`, held equal by `tests/page-frame.test.tsx`).
 */
export const DENIED_FEATURES = [
  "accelerometer", "ambient-light-sensor", "autoplay", "bluetooth", "browsing-topics", "camera", "clipboard-read",
  "clipboard-write", "compute-pressure", "display-capture", "encrypted-media", "fullscreen", "gamepad", "geolocation",
  "gyroscope", "hid", "identity-credentials-get", "idle-detection", "keyboard-map", "local-fonts", "magnetometer",
  "microphone", "midi", "otp-credentials", "payment", "picture-in-picture", "publickey-credentials-create",
  "publickey-credentials-get", "screen-wake-lock", "serial", "storage-access", "usb", "web-share", "window-management",
  "xr-spatial-tracking",
] as const; // prettier-ignore
export const ALLOW = DENIED_FEATURES.map((feature) => `${feature} 'none'`).join("; ");

/**
 * The refusal the console can already read in what it shows, so that nobody presses Run to be told no: the
 * deployment, the organisation's setting, and what the version records (the server's own rule,
 * `services/artifact_pages.py`, decides again whatever is said here). `null` when nothing known refuses it.
 */
export function knownRefusal({
  available,
  setting,
  revision,
}: {
  /** `GET /edition`'s `pages.available`; undefined until it is read. */
  available?: boolean;
  setting?: "on" | "off";
  /** A person's version; absent for a ticket's output, which records nothing of the kind. */
  revision?: { restricted?: boolean | null; provenance?: ArtifactProvenance | null };
}): PageRefusal | null {
  if (available === false) return "no_content_origin";
  if (setting === "off") return "pages_off";
  if (!revision) return null;
  const from = revision.provenance;
  const sources = from?.sources ?? [];
  if (revision.restricted || sources.some((source) => source.restricted)) return "restricted";
  if (from?.tainted || sources.some((source) => source.kind === "file")) return "tainted";
  return !from || from.truncated ? "provenance_unknown" : null;
}
