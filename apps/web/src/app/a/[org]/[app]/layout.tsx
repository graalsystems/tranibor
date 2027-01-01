// SPDX-License-Identifier: Apache-2.0
import type { Metadata } from "next";
import type { ReactNode } from "react";

/** The icon and the name on a phone's home screen are the app's: relative addresses, `manifest-src 'self'`. */
export async function generateMetadata({
  params,
}: {
  params: Promise<{ org: string; app: string }>;
}): Promise<Metadata> {
  const { org, app } = await params;
  const at = `/api/v1/public/apps/${encodeURIComponent(org)}/${encodeURIComponent(app)}`;
  return {
    manifest: `${at}/manifest`,
    icons: { icon: `${at}/icon`, apple: `${at}/icon` },
    appleWebApp: { capable: true },
  };
}

export default function OneAppLayout({ children }: { children: ReactNode }) {
  return children;
}
