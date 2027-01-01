// SPDX-License-Identifier: Apache-2.0
"use client";

import { useParams } from "next/navigation";
import { ScreenView } from "@/components/apps/shell/screen-view";

export default function ScreenPage() {
  const { screen } = useParams<{ screen: string }>();
  return <ScreenView id={decodeURIComponent(screen)} />;
}
