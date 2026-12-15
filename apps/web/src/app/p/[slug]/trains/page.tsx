// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { use, useState } from "react";
import {
  Alert,
  Button,
  Card,
  Empty,
  ErrorNote,
  ReadState,
  Input,
  StateBadge,
} from "@/components/ui";
import { api } from "@/lib/api";
import { duration, relative, shortDate } from "@/lib/format";
import type { PolicyDef, ReleasePage } from "@/lib/types";
import { BulkOutcomeNote } from "@/components/bulk-outcome";
import { onEach, type BulkOutcome } from "@/lib/bulk";
import {
  DataTable,
  type BulkAction,
  type DataColumn,
} from "@/components/data-table";
import { DocsLink } from "@/components/docs-link";
import { ConfirmedGesture } from "@/components/confirmed-gesture";
import { rich } from "@/components/project/rich";
import { useMessages } from "@/lib/i18n";

/**
 * The environments that have a release train: the keys of the active policy's `delivery.release_train`, in
 * the policy's order (S26-05). The page used to show a fixed `prod` and `staging`, whatever the
 * policy said — a train for an environment the project does not have, and none for one it has.
 */
function trainEnvironments(policy: PolicyDef): string[] {
  return Object.keys(policy.json?.delivery?.release_train ?? {});
}

export default function TrainsPage({
  params,
}: {
  params: Promise<{ slug: string }>;
}) {
  const { slug } = use(params);
  const { t } = useMessages();
  const policy = useQuery({
    queryKey: ["policy", slug],
    queryFn: () => api.policy(slug),
  });
  const envs = policy.data ? trainEnvironments(policy.data) : [];
  return (
    <div className="space-y-4">
      <Alert tone="warn">
        {t("project.trains.deprecated")}{" "}
        <DocsLink slug="use/workflows" testId="trains-deprecated">
          {t("project.trains.howToReplace")}
        </DocsLink>
      </Alert>
      {!policy.data ? (
        <ReadState lecture={policy} quoi={t("project.trains.read")} />
      ) : envs.length === 0 ? (
        <Empty title={t("project.trains.noneTitle")}>
          {t("project.trains.none")}
        </Empty>
      ) : (
        envs.map((env) => <TrainCard key={env} slug={slug} env={env} />)
      )}
      <History slug={slug} />
    </div>
  );
}

function TrainCard({ slug, env }: { slug: string; env: string }) {
  const queryClient = useQueryClient();
  const { t } = useMessages();
  const [reason, setReason] = useState("");
  const [error, setError] = useState<string | null>(null);
  const train = useQuery({
    queryKey: ["train", slug, env],
    queryFn: () => api.train(slug, env),
    refetchInterval: 15_000,
  });

  async function act(action: "depart" | "freeze" | "unfreeze") {
    setError(null);
    try {
      if (action === "depart") await api.departTrain(slug, env);
      if (action === "freeze") {
        if (!reason.trim()) {
          setError(t("project.trains.reasonRequired"));
          return;
        }
        await api.freezeTrain(slug, env, reason);
      }
      if (action === "unfreeze") await api.unfreezeTrain(slug, env);
      queryClient.invalidateQueries({ queryKey: ["train", slug, env] });
    } catch (cause) {
      setError(
        cause instanceof Error ? cause.message : t("project.trains.refused"),
      );
    }
  }

  const data = train.data;
  return (
    <Card
      title={t("project.trains.environment", { env })}
      action={
        data && (
          <StateBadge
            state={data.status}
            display={data.status}
            kind={data.frozen ? "blocked" : "work"}
          />
        )
      }
    >
      {!data ? (
        <ReadState
          lecture={train}
          quoi={t("project.trains.readTrain", { env })}
        />
      ) : (
        <div className="space-y-3">
          <p className="text-sm">
            {rich(t("project.trains.pending"), {
              count: <strong>{data.batch_size}</strong>,
            })}
            {data.next_departure && (
              <span className="text-ink-muted">
                {t("project.trains.departure", {
                  when: relative(data.next_departure),
                })}
              </span>
            )}
            {!data.window_open && (
              <span className="text-warn">
                {t("project.trains.outsideWindow")}
              </span>
            )}
          </p>
          <ul className="font-mono text-xs text-ink-muted">
            {data.pending_items?.map((key) => (
              <li key={key}>{key}</li>
            ))}
          </ul>
          {data.frozen && (
            <ErrorNote>
              {t("project.trains.frozen", {
                reason: data.freeze_reason ?? t("project.trains.noReason"),
              })}
            </ErrorNote>
          )}
          <div className="flex flex-wrap items-end gap-2">
            <Button
              tone="primary"
              onClick={() => act("depart")}
              disabled={data.frozen || data.batch_size === 0}
            >
              {t("project.trains.depart")}
            </Button>
            {data.frozen ? (
              <Button onClick={() => act("unfreeze")}>
                {t("project.trains.unfreeze")}
              </Button>
            ) : (
              <>
                <label className="flex min-w-0 flex-col gap-1">
                  <span className="text-xs text-ink-muted">
                    {t("project.trains.freezeReason")}
                  </span>
                  <Input
                    value={reason}
                    onChange={(event) => setReason(event.target.value)}
                    placeholder={t("project.trains.freezePlaceholder")}
                    className="w-auto min-w-56"
                  />
                </label>
                <Button tone="danger" onClick={() => act("freeze")}>
                  {t("project.trains.freeze")}
                </Button>
              </>
            )}
          </div>
          {error && <ErrorNote>{error}</ErrorNote>}
        </div>
      )}
    </Card>
  );
}

type Release = ReleasePage["items"][number];

/** Every batch of the project, page after page: the table searches, sorts and pages what it holds (ADR 0265 §6). */
async function allReleases(slug: string): Promise<Release[]> {
  const rows: Release[] = [];
  let cursor: string | undefined;
  for (;;) {
    const page = await api.releases(slug, undefined, { cursor, limit: 200 });
    rows.push(...page.items);
    if (!page.meta.has_more || !page.meta.next_cursor) return rows;
    cursor = page.meta.next_cursor;
  }
}

function seconds(release: Release): number | null {
  if (!release.started_at || !release.ended_at) return null;
  return (
    (new Date(release.ended_at).getTime() -
      new Date(release.started_at).getTime()) /
    1000
  );
}

/**
 * The batches the trains carried (rule A, ADR 0265): batch, environment, state, tickets, start, duration,
 * approver and verdict in the console's table, searchable by a ticket's key or title. Ticked batches that
 * wait for approval are approved together once confirmed; aborting one asks its own reason, on its row.
 */
function History({ slug }: { slug: string }) {
  const queryClient = useQueryClient();
  const { t } = useMessages();
  const [outcome, setOutcome] = useState<BulkOutcome | null>(null);
  const releases = useQuery({
    queryKey: ["releases", slug],
    queryFn: () => allReleases(slug),
  });
  const refresh = () =>
    queryClient.invalidateQueries({ queryKey: ["releases", slug] });
  const columns: DataColumn<Release>[] = [
    {
      key: "batch",
      header: t("project.trains.batch"),
      cell: (release) => (
        <span className="font-mono">R-{release.batch_no}</span>
      ),
      sortValue: (release) => release.batch_no,
    },
    {
      key: "env",
      header: t("project.trains.env"),
      cell: (release) => release.env,
      sortValue: (release) => release.env,
    },
    {
      key: "status",
      header: t("project.trains.status"),
      cell: (release) => (
        <StateBadge
          state={release.status}
          display={release.status}
          kind={
            release.status === "done"
              ? "terminal"
              : release.status === "rolled_back"
                ? "blocked"
                : "work"
          }
        />
      ),
      sortValue: (release) => release.status,
    },
    {
      key: "tickets",
      header: t("project.trains.tickets"),
      cell: (release) => (
        <span
          title={(release.items ?? [])
            .map((i) =>
              i.title ? `${i.work_item_key} ${i.title}` : i.work_item_key,
            )
            .join("\n")}
        >
          {release.items?.length ?? 0}
        </span>
      ),
      sortValue: (release) => release.items?.length ?? 0,
      align: "right",
    },
    {
      key: "when",
      header: t("project.trains.when"),
      cell: (release) => (
        <span title={shortDate(release.started_at)}>
          {relative(release.started_at)}
        </span>
      ),
      sortValue: (release) => release.started_at,
    },
    {
      key: "duration",
      header: t("project.trains.duration"),
      cell: (release) => duration(seconds(release)),
      sortValue: (release) => seconds(release),
    },
    {
      key: "approvedBy",
      header: t("project.trains.approvedBy"),
      cell: (release) =>
        release.approved_by ?? <span className="text-ink-muted">—</span>,
      sortValue: (release) => release.approved_by,
      className: "text-xs",
    },
    {
      key: "verdict",
      header: t("project.trains.verdict"),
      cell: (release) => (
        <span className="text-xs text-ink-muted">
          {String(release.verdict?.reason ?? (release.verdict?.go ? "go" : ""))}
        </span>
      ),
    },
    {
      key: "actions",
      header: <span className="sr-only">{t("project.trains.actions")}</span>,
      cell: (release) =>
        release.status === "awaiting_approval" ? (
          <ConfirmedGesture
            tonDuBouton="danger"
            question={t("project.trains.abortQuestion", {
              batch: release.batch_no,
              env: release.env,
            })}
            confirmer={t("project.trains.abortConfirm", {
              batch: release.batch_no,
            })}
            reason={{
              label: t("project.trains.why"),
              required: true,
            }}
            action={async (reason) => {
              await api.abortRelease(release.id, reason);
              await refresh();
            }}
          >
            {t("project.trains.abort")}
          </ConfirmedGesture>
        ) : null,
    },
  ];
  const bulkActions: BulkAction<Release>[] = [
    {
      key: "approve",
      label: t("project.trains.approve"),
      disabled: (rows) => rows.some((r) => r.status !== "awaiting_approval"),
      confirm: (rows) =>
        t("project.trains.approveBatchesQuestion", {
          n: rows.length,
          batches: rows
            .map((r) => `R-${r.batch_no} (${r.env}, ${r.items?.length ?? 0})`)
            .join(", "),
        }),
      run: async (rows) => {
        setOutcome(null);
        setOutcome(
          await onEach(
            rows,
            (r) => `R-${r.batch_no}`,
            (r) => api.approveRelease(r.id),
          ),
        );
        await refresh();
      },
    },
  ];
  return (
    <Card title={t("project.trains.history")}>
      {!releases.data ? (
        <ReadState lecture={releases} quoi={t("project.trains.readBatches")} />
      ) : (
        <div className="space-y-3" data-testid="releases">
          {outcome && (
            <BulkOutcomeNote outcome={outcome} testId="releases-outcome" />
          )}
          <DataTable
            rows={releases.data}
            columns={columns}
            rowKey={(release) => release.id}
            searchText={(release) =>
              [
                `R-${release.batch_no}`,
                release.env,
                release.status,
                release.approved_by ?? "",
                ...(release.items ?? []).flatMap((i) => [
                  i.work_item_key,
                  i.title ?? "",
                ]),
              ].join(" ")
            }
            searchPlaceholder={t("project.trains.search")}
            bulkActions={bulkActions}
            caption={t("project.trains.history")}
            empty={t("project.trains.noBatch")}
            initialSort={{ key: "batch", direction: "desc" }}
          />
        </div>
      )}
    </Card>
  );
}
