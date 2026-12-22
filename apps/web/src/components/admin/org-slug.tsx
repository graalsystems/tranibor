// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery } from "@tanstack/react-query";
import { ConfirmedGesture } from "@/components/confirmed-gesture";
import { Card } from "@/components/ui";
import { api } from "@/lib/api";
import { useMessages } from "@/lib/i18n";
import { useSession } from "@/lib/session";
import { richMessage } from "./rich-message";

const SLUG = /^[a-z0-9][a-z0-9-]*$/;

/**
 * The organisation's slug (S40-24), which only a platform administrator changes, behind a confirmation that
 * lists what the change breaks. Global memories follow the slug (they live under a key pinned at the first
 * change), so they are not on that list.
 */
export function OrgSlugCard({ org }: { org: string }) {
  const { selectOrg } = useSession();
  const { t } = useMessages();
  // The same read the sign-in card does: only a platform administrator is answered (403 otherwise).
  const platform = useQuery({
    queryKey: ["platform-identity"],
    queryFn: () => api.platformIdentity(),
    retry: false,
  });

  async function changeSlug(typed: string) {
    if (!SLUG.test(typed)) throw new Error(t("admin.organisation.slugInvalid"));
    if (typed === org) throw new Error(t("admin.organisation.slugSame"));
    await api.updateOrg(org, { slug: typed });
    // The console follows the organisation: remember the new slug, then reload so nothing keyed by the
    // old one survives.
    selectOrg(typed);
    window.location.assign(
      new URL("/admin/settings", window.location.origin).toString(),
    );
  }

  return (
    <Card title={t("admin.settings.identifier")}>
      <p className="text-sm text-ink-muted">
        {richMessage(t("admin.organisation.slugLine"), {
          slug: (
            <code className="font-mono text-ink" data-verbatim>
              {org}
            </code>
          ),
        })}
      </p>
      {platform.isSuccess && (
        <div className="mt-3">
          <ConfirmedGesture
            ton="primary"
            question={
              <>
                {richMessage(t("admin.organisation.slugQuestion"), {
                  slug: <code className="font-mono">{org}</code>,
                  mcp: (
                    <code className="font-mono">
                      /mcp/projects/{org}:&lt;project&gt;
                    </code>
                  ),
                  a2a: <code className="font-mono">/a2a/orgs/{org}</code>,
                  idp: (
                    <code className="font-mono">
                      tranibor:{org}:&lt;group&gt;
                    </code>
                  ),
                  cli: <code className="font-mono">--org {org}</code>,
                })}
              </>
            }
            confirmer={t("admin.organisation.changeSlug")}
            reason={{ label: t("admin.organisation.newSlug"), required: true }}
            action={changeSlug}
          >
            {t("admin.organisation.changeSlug")}
          </ConfirmedGesture>
        </div>
      )}
    </Card>
  );
}
