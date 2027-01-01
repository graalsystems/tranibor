// SPDX-License-Identifier: Apache-2.0
import type { Metadata, Viewport } from "next";
import type { ReactNode } from "react";

// What the root layout says is the console's: an app states its own, and nothing of it is inherited.
export const metadata: Metadata = { manifest: null, description: null };

// `cover`: the frame pads itself with `env(safe-area-inset-*)`.
export const viewport: Viewport = {
  width: "device-width",
  initialScale: 1,
  viewportFit: "cover",
  colorScheme: "dark light",
};

export default function AppsLayout({ children }: { children: ReactNode }) {
  return children;
}
