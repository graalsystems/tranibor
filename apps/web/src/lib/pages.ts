// SPDX-License-Identifier: Apache-2.0
import type { ArtifactPageRefused } from "@tranibor/contracts/api";
import type { ArtifactProvenance } from "@tranibor/contracts/schemas";

/** Why the server does not run a page (S95-15, ADR 0301 points 1 to 3). */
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
  sourced: true,
  too_large: true,
  no_browser_session: true,
  altered: true,
  too_many: true,
  invalid_report: true,
};
/** The refusals its administrator can change, in the organisation's "Web pages and diagrams" card. */
export const CHOSEN_BY_THE_ORGANISATION: ReadonlySet<PageRefusal> = new Set(["pages_off", "sourced"]);
export const isRefusal = (code: unknown): code is PageRefusal => typeof code === "string" && Object.hasOwn(REFUSALS, code);

/** The types the frame shows: a page a model wrote, and a diagram and a report the platform's own page draws. */
export type PageType = "html" | "mermaid" | "report";
export const isPage = (type: string | null | undefined): type is PageType => type === "html" || type === "mermaid" || type === "report";
/** The platform draws these at once: nothing of the model runs in their page (ADR 0301 point 1, ADR 0309 §3). */
export const isDrawnByThePlatform = (type: PageType): boolean => type !== "html";
/** The file each is downloaded as (`artifact_exports`' source export). */
export const PAGE_EXTENSION: Record<PageType, string> = { html: "html", mermaid: "mmd", report: "json" };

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
  type,
}: {
  /** `GET /edition`'s `pages.available`; undefined until it is read. */
  available?: boolean;
  /** The organisation's `artifacts.pages`; undefined where the caller does not know it. */
  setting?: "all" | "not_sourced" | "off";
  /** A person's version; absent for a ticket's output, which counts as made from sources. */
  revision?: { restricted?: boolean | null; provenance?: ArtifactProvenance | null; own?: boolean };
  /** A report's page runs nothing of the model: neither the setting nor what it was made from decides (ADR 0309 §3). */
  type?: PageType;
}): PageRefusal | null {
  if (available === false) return "no_content_origin";
  if (type === "report") return null;
  if (setting === "off") return "pages_off";
  // A page refused only for its sources opens inert (ADR 0338 §5): the server says so with its address. A diagram,
  // drawn by a script, would show nothing inert: it stays its source.
  const unlessAll = setting === "not_sourced" && type !== "html" ? "sourced" : null;
  if (!revision) return unlessAll;
  const from = revision.provenance;
  const sources = from?.sources ?? [];
  if (revision.restricted || sources.some((source) => source.restricted)) return "restricted";
  // Its owner's own file and nothing restricted: the server opens a page without its scripts (ADR 0374).
  if (revision.own && type === "html" && from?.tainted && !from.truncated) return null;
  if (from?.tainted || sources.some((source) => source.kind === "file")) return "tainted";
  if (!from || from.truncated) return "provenance_unknown";
  return sources.length > 0 ? unlessAll : null;
}
