// SPDX-License-Identifier: Apache-2.0
"use client";

import { useState } from "react";
import { RunsFilterSelect, SpaceRuns, type RunsFilter } from "@/components/space/runs";
import { useSession } from "@/lib/session";

/** The work items of the person's space, newest first, open or ended (`listMySpaceRuns`). */
export default function SpaceRunsPage() {
  const { org } = useSession();
  const [filter, setFilter] = useState<RunsFilter>("all");
  return (
    <div className="space-y-4">
      <RunsFilterSelect value={filter} onChange={setFilter} />
      <SpaceRuns org={org} filter={filter} />
    </div>
  );
}
