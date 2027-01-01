// SPDX-License-Identifier: Apache-2.0
import { redirect } from "next/navigation";

/** The app's address is its first screen, inside the scope `/a/{org}/{app}/` of what is installed. */
export default async function AppRootPage({ params }: { params: Promise<{ org: string; app: string }> }) {
  const { org, app } = await params;
  redirect(`/a/${encodeURIComponent(org)}/${encodeURIComponent(app)}/s`);
}
