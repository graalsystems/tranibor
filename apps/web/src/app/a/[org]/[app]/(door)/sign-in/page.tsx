// SPDX-License-Identifier: Apache-2.0
"use client";

import { useParams } from "next/navigation";
import { SignIn } from "@/components/apps/shell/sign-in";

export default function SignInPage() {
  const { org, app } = useParams<{ org: string; app: string }>();
  return <SignIn org={org} app={app} />;
}
