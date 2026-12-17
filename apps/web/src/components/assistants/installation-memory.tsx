// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { AddToMemory, Decide, profileInForce } from "@/components/assistants/memory-add";
import { ObjectView } from "@/components/object-fields";
import { Badge, Card, Empty, ErrorNote, ReadState } from "@/components/ui";
import { isProposed } from "@/lib/assistants";
import { assistantsApi, type MemoryFactView } from "@/lib/assistants-api";
import { useMessages } from "@/lib/i18n";

type Ref = { org: string; slug: string };
type Body = Parameters<typeof assistantsApi.installationMemoryAction>[3];

function InstallationSpace({ org, slug, space }: Ref & { space: string }) {
  const { t } = useMessages();
  const client = useQueryClient();
  const key = ["installation-memory", org, slug, space];
  const memory = useQuery({
    queryKey: key,
    queryFn: () => assistantsApi.installationMemory(org, slug, space),
  });
  const [error, setError] = useState<string | null>(null);
  const send = async (body: Body) => {
    await assistantsApi.installationMemoryAction(org, slug, space, body);
    await client.invalidateQueries({ queryKey: key });
  };
  const act = (body: Body) => async () => {
    setError(null);
    try {
      await send(body);
    } catch (cause) {
      setError(
        cause instanceof Error ? cause.message : t("assistants.common.refused"),
      );
    }
  };
  const data = memory.data;
  const facts: MemoryFactView[] = (data?.subjects ?? []).flatMap(
    (s) => s.facts ?? [],
  );
  const profiles = (data?.subjects ?? []).flatMap((s) => s.profiles ?? []);
  const current = profileInForce(profiles);
  return (
    <Card
      padding="sm"
      title={space.replaceAll("_", " ")}
      eyebrow={
        data
          ? t("assistants.common.writes", { writes: data.writes })
          : undefined
      }
    >
      <ReadState lecture={memory} quoi={t("assistants.common.thisMemory")} />
      {error && <ErrorNote>{error}</ErrorNote>}
      {data && (
        <div className="space-y-3">
          {facts.length === 0 && profiles.length === 0 && (
            <Empty>{t("assistants.installationMemory.empty")}</Empty>
          )}
          <ul className="space-y-2">
            {facts.map((fact) => (
              <li
                key={fact.id}
                className="flex flex-wrap items-center justify-between gap-2 text-sm"
              >
                <span>
                  {fact.content}{" "}
                  {isProposed(fact.status) && (
                    <Badge tone="waiting">
                      {t("assistants.common.proposed")}
                    </Badge>
                  )}
                </span>
                {isProposed(fact.status) && (
                  <Decide
                    onConfirm={act({ action: "confirm", fact_id: fact.id })}
                    onReject={act({ action: "reject", fact_id: fact.id })}
                  />
                )}
              </li>
            ))}
            {profiles.map((p) => (
              <li key={p.version} className="space-y-1 text-sm">
                <div className="flex items-center justify-between gap-2">
                  <span>
                    {t("assistants.common.profileVersion", {
                      version: p.version,
                    })}{" "}
                    <Badge tone={isProposed(p.status) ? "waiting" : "neutral"}>
                      {p.status}
                    </Badge>
                  </span>
                  {isProposed(p.status) && (
                    <Decide
                      onConfirm={act({ action: "confirm", version: p.version })}
                      onReject={act({ action: "reject", version: p.version })}
                    />
                  )}
                </div>
                <ObjectView value={p.document} />
              </li>
            ))}
          </ul>
          <AddToMemory
            key={current?.version}
            kind={data.kind}
            profile={current?.document}
            onAdd={(body) => send(body)}
          />
        </div>
      )}
    </Card>
  );
}

/** The installation's own memory (what every user of the assistant shares), for its owners. */
export function InstallationMemory({
  org,
  slug,
  spaces,
}: Ref & { spaces: string[] }) {
  const { t } = useMessages();
  if (spaces.length === 0) return null;
  return (
    <Card
      title={t("assistants.installationMemory.title")}
      eyebrow={t("assistants.installationMemory.eyebrow")}
    >
      <div className="space-y-3">
        {spaces.map((space) => (
          <InstallationSpace key={space} org={org} slug={slug} space={space} />
        ))}
      </div>
    </Card>
  );
}
