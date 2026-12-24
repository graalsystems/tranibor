// SPDX-License-Identifier: Apache-2.0
"use client";

import { use } from "react";
import { OwnSkillView } from "@/components/skills/own-skill-view";

/**
 * A skill of a person or of a project (ADR 0362). Under `/skills/own/`, so that no name of a skill of the
 * organisation can hide it.
 */
export default function OwnSkillPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  return <OwnSkillView id={id} />;
}
