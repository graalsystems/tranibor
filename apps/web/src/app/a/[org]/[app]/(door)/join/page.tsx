// SPDX-License-Identifier: Apache-2.0
"use client";

import { useParams } from "next/navigation";
import { Join } from "@/components/apps/shell/join";

export default function JoinPage() {
  const { org, app } = useParams<{ org: string; app: string }>();
  return <Join org={org} app={app} />;
}
