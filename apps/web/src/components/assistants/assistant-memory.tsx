// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { AddToMemory, Decide, profileInForce } from "@/components/assistants/memory-add";
import { ObjectView } from "@/components/object-fields";
import { ConfirmedGesture } from "@/components/confirmed-gesture";
import {
  Badge,
  Button,
  Card,
  Empty,
  ErrorNote,
  ReadState,
} from "@/components/ui";
import {
  assistantsApi,
  type MemoryFactView,
  type MemorySpace,
} from "@/lib/assistants-api";
import { isProposed } from "@/lib/assistants";
import { useMessages } from "@/lib/i18n";
import type { Translate } from "@/lib/next-step";

type Ref = { org: string; slug: string };
type SubjectOf = MemorySpace["subjects"][number];

function subjectKey(s: SubjectOf): string | undefined {
  const subject = s.subject as { key?: string } | null | undefined;
  return subject?.key;
}

function subjectLabel(s: SubjectOf, t: Translate): string {
  const subject = s.subject as
    | { type?: string; key?: string }
    | null
    | undefined;
  return subject?.key
    ? t("assistants.memory.subjectLabel", {
        type: subject.type ?? t("assistants.memory.subject"),
        key: subject.key,
      })
    : t("assistants.memory.aboutYou");
}

/** One space's decisions, shared by the memory page and the cards of a conversation. */
function useMemoryActions({ org, slug }: Ref, space: string) {
  const { t } = useMessages();
  const client = useQueryClient();
  const [error, setError] = useState<string | null>(null);
  const refresh = () =>
    client.invalidateQueries({ queryKey: ["assistant-memory", org, slug] });
  const guard = (run: () => Promise<unknown>) => async () => {
    setError(null);
    try {
      await run();
      await refresh();
    } catch (cause) {
      setError(
        cause instanceof Error ? cause.message : t("assistants.common.refused"),
      );
    }
  };
  return {
    error,
    fact: (
      subject: string | undefined,
      fact: MemoryFactView,
      action: "confirm" | "reject" | "pin" | "unpin",
    ) =>
      guard(() =>
        assistantsApi.memoryAction(
          org,
          slug,
          space,
          { action, fact_id: fact.id },
          subject,
        ),
      ),
    profile: (
      subject: string | undefined,
      version: number,
      action: "confirm" | "reject",
    ) =>
      guard(() =>
        assistantsApi.memoryAction(
          org,
          slug,
          space,
          { action, version },
          subject,
        ),
      ),
    forget: (subject: string | undefined, fact: MemoryFactView) =>
      guard(() =>
        assistantsApi.deleteMemory(org, slug, space, fact.id, subject),
      ),
    forgetAll: (subject: string | undefined) =>
      guard(() =>
        assistantsApi.deleteMemory(org, slug, space, undefined, subject),
      ),
    /** What the person writes themselves (`add`): active at once. */
    add: async (
      body: Parameters<typeof assistantsApi.memoryAction>[3],
      subject?: string,
    ) => {
      await assistantsApi.memoryAction(org, slug, space, body, subject);
      await refresh();
    },
  };
}

function download(value: unknown, name: string) {
  const blob = new Blob([JSON.stringify(value, null, 2)], {
    type: "application/json",
  });
  const link = document.createElement("a");
  link.href = URL.createObjectURL(blob);
  link.download = name;
  link.click();
  URL.revokeObjectURL(link.href);
}

const exportSpace = (space: MemorySpace) =>
  download(space, `${space.space}.json`);

/** Everything the assistant remembers of the person, in every space, to keep or carry elsewhere. */
function ExportEverything({ org, slug }: Ref) {
  const { t } = useMessages();
  const [error, setError] = useState<string | null>(null);
  return (
    <div className="space-y-2">
      <Button
        size="sm"
        tone="default"
        onClick={async () => {
          setError(null);
          try {
            download(
              await assistantsApi.exportMemory(org, slug),
              `${slug}-memory.json`,
            );
          } catch (cause) {
            setError(
              cause instanceof Error
                ? cause.message
                : t("assistants.memory.exportRefused"),
            );
          }
        }}
      >
        {t("assistants.memory.exportAll")}
      </Button>
      {error && <ErrorNote>{error}</ErrorNote>}
    </div>
  );
}

/** What the assistant remembers of me in one space: confirm, reject, pin, delete, export. */
export function MemorySpaceCard({ org, slug, space }: Ref & { space: string }) {
  const { t } = useMessages();
  const memory = useQuery({
    queryKey: ["assistant-memory", org, slug, space],
    queryFn: () => assistantsApi.memory(org, slug, space),
  });
  const act = useMemoryActions({ org, slug }, space);
  const data = memory.data;
  // Under a subject's key, the form does not know whose profile is written until the key is typed.
  const mine = data?.scope === "user" ? profileInForce(data.subjects.flatMap((s) => s.profiles ?? [])) : undefined;
  return (
    <Card
      title={space.replaceAll("_", " ")}
      action={
        data && (
          <div className="flex gap-2">
            <Button size="sm" tone="default" onClick={() => exportSpace(data)}>
              {t("assistants.common.export")}
            </Button>
            <ConfirmedGesture
              question={t("assistants.memory.forgetQuestion")}
              confirmer={t("assistants.memory.forgetAll")}
              action={act.forgetAll(undefined)}
            >
              {t("assistants.memory.forgetAll")}
            </ConfirmedGesture>
          </div>
        )
      }
    >
      <ReadState lecture={memory} quoi={t("assistants.common.thisMemory")} />
      {act.error && <ErrorNote>{act.error}</ErrorNote>}
      {data && (
        <div className="space-y-4">
          <p className="text-xs text-ink-muted">
            {data.scope === "user_subject"
              ? t("assistants.memory.perSubject")
              : t("assistants.memory.aboutYou")}{" "}
            · {t("assistants.common.writes", { writes: data.writes })}
          </p>
          {data.subjects.length === 0 && (
            <Empty>{t("assistants.memory.empty")}</Empty>
          )}
          {data.subjects.map((s) => {
            const key = subjectKey(s);
            return (
              <div key={key ?? "self"} className="space-y-2">
                {data.scope === "user_subject" && (
                  <h3 className="text-sm font-medium">{subjectLabel(s, t)}</h3>
                )}
                <ul className="space-y-2">
                  {(s.facts ?? []).map((fact) => (
                    <li
                      key={fact.id}
                      className="flex flex-wrap items-center justify-between gap-2 text-sm"
                    >
                      <span>
                        {fact.content}{" "}
                        {fact.pinned && (
                          <Badge tone="info">
                            {t("assistants.memory.pinned")}
                          </Badge>
                        )}{" "}
                        {isProposed(fact.status) && (
                          <Badge tone="waiting">
                            {t("assistants.common.proposed")}
                          </Badge>
                        )}
                      </span>
                      <span className="flex gap-1">
                        {isProposed(fact.status) && (
                          <Decide
                            onConfirm={act.fact(key, fact, "confirm")}
                            onReject={act.fact(key, fact, "reject")}
                          />
                        )}
                        <Button
                          size="sm"
                          tone="default"
                          onClick={act.fact(
                            key,
                            fact,
                            fact.pinned ? "unpin" : "pin",
                          )}
                        >
                          {fact.pinned
                            ? t("assistants.memory.unpin")
                            : t("assistants.memory.pin")}
                        </Button>
                        <Button
                          size="sm"
                          tone="danger"
                          onClick={act.forget(key, fact)}
                        >
                          {t("assistants.common.delete")}
                        </Button>
                      </span>
                    </li>
                  ))}
                  {(s.profiles ?? []).map((p) => (
                    <li key={p.version} className="space-y-1 text-sm">
                      <div className="flex items-center justify-between gap-2">
                        <span>
                          {t("assistants.common.profileVersion", {
                            version: p.version,
                          })}{" "}
                          <Badge
                            tone={isProposed(p.status) ? "waiting" : "neutral"}
                          >
                            {p.status}
                          </Badge>
                        </span>
                        {isProposed(p.status) && (
                          <Decide
                            onConfirm={act.profile(key, p.version, "confirm")}
                            onReject={act.profile(key, p.version, "reject")}
                          />
                        )}
                      </div>
                      <ObjectView value={p.document} />
                    </li>
                  ))}
                </ul>
              </div>
            );
          })}
          <AddToMemory
            key={mine?.version}
            kind={data.kind}
            profile={mine?.document}
            askSubject={data.scope === "user_subject"}
            onAdd={act.add}
          />
        </div>
      )}
    </Card>
  );
}

/** The memory page of an assistant: every space it declares. */
export function AssistantMemory({
  org,
  slug,
  spaces,
}: Ref & { spaces: string[] }) {
  const { t } = useMessages();
  if (spaces.length === 0)
    return (
      <Empty title={t("assistants.memory.noMemoryTitle")}>
        {t("assistants.memory.noMemory")}
      </Empty>
    );
  return (
    <div className="space-y-4">
      <p className="text-sm text-ink-muted">{t("assistants.memory.intro")}</p>
      <ExportEverything org={org} slug={slug} />
      {spaces.map((space) => (
        <MemorySpaceCard key={space} org={org} slug={slug} space={space} />
      ))}
    </div>
  );
}

/** What the assistant proposes to remember, as cards to confirm or reject (a conversation's side). */
export function MemoryProposals({
  org,
  slug,
  spaces,
}: Ref & { spaces: string[] }) {
  return (
    <div className="space-y-2" data-testid="memory-proposals">
      {spaces.map((space) => (
        <SpaceProposals key={space} org={org} slug={slug} space={space} />
      ))}
    </div>
  );
}

function SpaceProposals({ org, slug, space }: Ref & { space: string }) {
  const memory = useQuery({
    queryKey: ["assistant-memory", org, slug, space],
    queryFn: () => assistantsApi.memory(org, slug, space),
  });
  const cards: Proposal[] = [];
  for (const s of memory.data?.subjects ?? []) {
    for (const fact of s.facts ?? [])
      if (isProposed(fact.status))
        cards.push({ space, subject: subjectKey(s), fact });
    for (const p of s.profiles ?? [])
      if (isProposed(p.status))
        cards.push({
          space,
          subject: subjectKey(s),
          version: p.version,
          document: p.document,
        });
  }
  return (
    <>
      {cards.map((card) => (
        <ProposalCard
          key={`${card.subject}/${card.fact?.id ?? card.version}`}
          org={org}
          slug={slug}
          {...card}
        />
      ))}
    </>
  );
}

interface Proposal {
  space: string;
  subject?: string;
  fact?: MemoryFactView;
  version?: number;
  document?: unknown;
}

function ProposalCard({
  org,
  slug,
  space,
  subject,
  fact,
  version,
  document,
}: Ref & Proposal) {
  const { t } = useMessages();
  const act = useMemoryActions({ org, slug }, space);
  return (
    <Card
      padding="sm"
      title={t("assistants.memory.proposes")}
      eyebrow={space.replaceAll("_", " ")}
    >
      <p className="text-sm">
        {fact ? fact.content : <code>{JSON.stringify(document)}</code>}
      </p>
      {act.error && <ErrorNote>{act.error}</ErrorNote>}
      <div className="mt-3 flex gap-2">
        {(["confirm", "reject"] as const).map((action) => (
          <Button
            key={action}
            size="sm"
            tone={action === "confirm" ? "primary" : "default"}
            onClick={
              fact
                ? act.fact(subject, fact, action)
                : act.profile(subject, version ?? 0, action)
            }
          >
            {action === "confirm"
              ? t("assistants.common.confirm")
              : t("assistants.common.reject")}
          </Button>
        ))}
      </div>
    </Card>
  );
}
