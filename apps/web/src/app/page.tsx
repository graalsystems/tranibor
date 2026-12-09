// SPDX-License-Identifier: Apache-2.0
"use client";

import { HomeColumns } from "@/components/home/home-columns";
import { HomeHero } from "@/components/home/home-hero";
import { NeedsOkBand } from "@/components/home/needs-ok-band";
import { PickUp } from "@/components/home/pick-up";
import { useSession } from "@/lib/session";

/** The home: a greeting and the box to ask in, what waits for the person's OK, where they left off, and the three lists. */
export default function HomePage() {
  const { org } = useSession();
  return (
    <div className="mx-auto w-full max-w-5xl space-y-12 pb-10">
      <HomeHero />
      <NeedsOkBand org={org} />
      <PickUp />
      <HomeColumns org={org} />
    </div>
  );
}
