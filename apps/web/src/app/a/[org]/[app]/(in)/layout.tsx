// SPDX-License-Identifier: Apache-2.0
"use client";

import { useParams } from "next/navigation";
import type { ReactNode } from "react";
import { SignedApp } from "@/components/apps/shell/frame";

/** The pages that need a session, in the app's frame, which stays from one to the next. */
export default function SignedLayout({ children }: { children: ReactNode }) {
  const { org, app } = useParams<{ org: string; app: string }>();
  return (
    <SignedApp org={org} app={app}>
      {children}
    </SignedApp>
  );
}
