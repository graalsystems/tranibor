// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { use, useState } from "react";
import {
  Button,
  Card,
  Empty,
  ErrorNote,
  ReadState,
  Input,
  StateBadge,
} from "@/components/ui";
import { api } from "@/lib/api";
import { relative, shortDate } from "@/lib/format";
import type { PolicyDef } from "@/lib/types";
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

function History({ slug }: { slug: string }) {
  const queryClient = useQueryClient();
  const { t } = useMessages();
  const releases = useQuery({
    queryKey: ["releases", slug],
    queryFn: () => api.releases(slug),
  });
  return (
    <Card title={t("project.trains.history")}>
      <div className="overflow-x-auto">
        <table>
          <thead>
            <tr>
              <th>{t("project.trains.batch")}</th>
              <th>{t("project.trains.env")}</th>
              <th>{t("project.trains.status")}</th>
              <th>{t("project.trains.tickets")}</th>
              <th>{t("project.trains.when")}</th>
              <th>{t("project.trains.verdict")}</th>
              <th>
                <span className="sr-only">{t("project.trains.actions")}</span>
              </th>
            </tr>
          </thead>
          <tbody>
            {(releases.data?.items ?? []).map((release) => (
              <tr key={release.id}>
                <td>R-{release.batch_no}</td>
                <td>{release.env}</td>
                <td>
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
                </td>
                <td>{release.items?.length ?? 0}</td>
                <td title={shortDate(release.started_at)}>
                  {relative(release.started_at)}
                </td>
                <td className="text-xs text-ink-muted">
                  {String(
                    release.verdict?.reason ??
                      (release.verdict?.go ? "go" : ""),
                  )}
                </td>
                <td>
                  {release.status === "awaiting_approval" && (
                    <span className="flex flex-wrap gap-2">
                      <ConfirmedGesture
                        tonDuBouton="primary"
                        ton="primary"
                        question={t("project.trains.approveQuestion", {
                          batch: release.batch_no,
                          count: release.items?.length ?? 0,
                          env: release.env,
                        })}
                        confirmer={t("project.trains.approveConfirm", {
                          batch: release.batch_no,
                        })}
                        action={async () => {
                          await api.approveRelease(release.id);
                          await queryClient.invalidateQueries({
                            queryKey: ["releases", slug],
                          });
                        }}
                      >
                        {t("project.trains.approve")}
                      </ConfirmedGesture>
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
                          await queryClient.invalidateQueries({
                            queryKey: ["releases", slug],
                          });
                        }}
                      >
                        {t("project.trains.abort")}
                      </ConfirmedGesture>
                    </span>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <ReadState lecture={releases} quoi={t("project.trains.readBatches")} />
      {releases.data?.items.length === 0 && (
        <Empty>{t("project.trains.noBatch")}</Empty>
      )}
    </Card>
  );
}
