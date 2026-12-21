// SPDX-License-Identifier: Apache-2.0
"use client";

import { SpaceAutomations } from "@/components/space/automations";
import { isFrozen, useMySpace } from "@/components/space/my-space";
import { Lead } from "@/components/ui";
import { useMessages } from "@/lib/i18n";
import { useSession } from "@/lib/session";

/** Everything that runs in the person's name, as one list, with pause, resume and delete (ADR 0348 §8). */
export default function SpaceAutomationsPage() {
  const { t } = useMessages();
  const { org } = useSession();
  const space = useMySpace(org).data;
  return (
    <div className="space-y-4">
      <Lead>{t("shell.space.automationsLead")}</Lead>
      <SpaceAutomations org={org} readOnly={isFrozen(space)} />
    </div>
  );
}
