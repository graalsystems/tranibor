// SPDX-License-Identifier: Apache-2.0
"use client";

/**
 * The console's page of an unknown address, loaded when it is drawn: the framework names the root's
 * not-found in every page, those under `/a/` included (see `console-root-lazy.tsx`).
 */
import dynamic from "next/dynamic";

const ConsoleNotFound = dynamic(() => import("./console-not-found"));

export default function NotFound() {
  return <ConsoleNotFound />;
}
