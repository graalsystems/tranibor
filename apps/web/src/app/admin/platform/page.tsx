// SPDX-License-Identifier: Apache-2.0
"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { CapacityCard } from "@/components/admin/capacity-card";
import { GatewayKeysCard } from "@/components/admin/gateway-keys";
import { richMessage } from "@/components/admin/rich-message";
import {
  Alert,
  Button,
  Card,
  Code,
  Empty,
  ReadState,
  Field,
  Input,
  StateBadge,
} from "@/components/ui";
import { api, ApiError } from "@/lib/api";
import { useMessages, type MessageKey } from "@/lib/i18n";
import { sourceFile } from "@/lib/publishing";
import type { AgentBackendInfo, ExecutorInfo } from "@/lib/types";

const DOCS = sourceFile("docs");

/** What each executor kind is, in one line, and the procedure that sets it up (all five exist in docs/procedures). */
const EXECUTORS: Record<ExecutorInfo["kind"], MessageKey> = {
  agent_sandbox: "admin.platform.executor.agentSandbox",
  k8s_job: "admin.platform.executor.k8sJob",
  tekton: "admin.platform.executor.tekton",
  aca: "admin.platform.executor.aca",
  local_docker: "admin.platform.executor.localDocker",
  outpost: "admin.platform.executor.outpost",
};

/** What an executor needs before a deployment can turn it on. */
const NEEDS: Partial<Record<ExecutorInfo["kind"], MessageKey>> = {
  agent_sandbox: "admin.platform.needs.agentSandbox",
  tekton: "admin.platform.needs.tekton",
  aca: "admin.platform.needs.aca",
  local_docker: "admin.platform.needs.localDocker",
};

/**
 * What the platform runs: the coding agents (backends) and the executors that host their stages.
 * How people sign in to the instance is on the Identity page (S44-04), not here.
 */
export default function PlatformPage() {
  const { t } = useMessages();
  const backends = useQuery({
    queryKey: ["backends"],
    queryFn: () => api.backends(),
  });
  const executors = useQuery({
    queryKey: ["executors"],
    queryFn: () => api.executors(),
  });
  // What runs first, then what this deployment does not offer (S44-04): five rows of the same
  // weight read as if the first one, `agent_sandbox`, were the one in use.
  const ordered = [...(executors.data ?? [])].sort(
    (a, b) => Number(b.enabled !== false) - Number(a.enabled !== false),
  );
  const running = ordered.filter((executor) => executor.enabled !== false);
  return (
    <div className="grid gap-4 lg:grid-cols-2">
      <CapacityCard />
      <Card title={t("admin.platform.backendsTitle")}>
        <p className="mb-3 text-xs text-ink-muted">
          {richMessage(t("admin.platform.backendsIntro"), {
            link: (
              <a className="underline" href={`${DOCS}/concepts.md#actor`}>
                {t("admin.platform.actorLink")}
              </a>
            ),
          })}
        </p>
        <p className="mb-3 text-xs text-ink-muted">
          {richMessage(t("admin.platform.backendsNote"), {
            env: <Code>TRANIBOR_ALLOWED_AGENT_BACKENDS</Code>,
            chart: <Code>defaultBackend</Code>,
          })}
        </p>
        <ul className="space-y-3 text-xs">
          {(backends.data ?? []).map((backend) => (
            <BackendRow key={backend.name} backend={backend} />
          ))}
        </ul>
        <ReadState
          lecture={backends}
          quoi={t("admin.platform.readingBackends")}
        />
        {backends.data?.length === 0 && (
          <Empty>{t("admin.platform.noBackend")}</Empty>
        )}
      </Card>
      <Card title={t("admin.platform.executorsTitle")}>
        <p className="mb-3 text-xs text-ink-muted">
          {richMessage(t("admin.platform.executorsIntro"), {
            chart: <Code>global.runner.allowedExecutors</Code>,
            env: <Code>TRANIBOR_EXECUTOR_KIND</Code>,
          })}
        </p>
        {executors.data && (
          <p className="mb-3 text-sm" data-testid="executors-running">
            {running.length === 0
              ? t("admin.platform.noneRunning")
              : richMessage(t("admin.platform.running"), {
                  executors: running.map((executor, index) => (
                    <span key={executor.kind}>
                      {index > 0 &&
                        (index === running.length - 1
                          ? t("admin.platform.or")
                          : ", ")}
                      <span className="font-mono" data-verbatim>
                        {executor.kind}
                      </span>
                    </span>
                  )),
                })}
          </p>
        )}
        <ul className="space-y-2 text-xs">
          {ordered.map((executor) => (
            <li key={executor.kind} data-testid={`executor-${executor.kind}`}>
              <div className="flex items-center gap-2">
                <StateBadge
                  state={executor.enabled === false ? "disabled" : "ok"}
                  display={
                    executor.enabled === false
                      ? t("admin.platform.notOn")
                      : t("admin.platform.inUse")
                  }
                  kind={executor.enabled === false ? "blocked" : "terminal"}
                />
                <span className="font-mono" data-verbatim>
                  {executor.kind}
                </span>
              </div>
              <p className="text-ink-muted">
                {t(EXECUTORS[executor.kind])}{" "}
                {executor.enabled === false && NEEDS[executor.kind]
                  ? `${t(NEEDS[executor.kind]!)} `
                  : ""}
                <a
                  className="underline"
                  href={`${DOCS}/procedures/connector.runtime.${executor.kind}.md`}
                >
                  {t("admin.platform.procedure")}
                </a>
              </p>
            </li>
          ))}
        </ul>
        <ReadState
          lecture={executors}
          quoi={t("admin.platform.readingExecutors")}
        />
        {executors.data?.length === 0 && (
          <Empty>{t("admin.platform.noExecutor")}</Empty>
        )}
      </Card>
      <div className="lg:col-span-2">
        <GatewayKeysCard />
      </div>
    </div>
  );
}

function BackendRow({ backend }: { backend: AgentBackendInfo }) {
  const client = useQueryClient();
  const { t } = useMessages();
  const [asking, setAsking] = useState(false);
  const [reason, setReason] = useState("");
  const change = useMutation({
    mutationFn: (enabled: boolean) =>
      api.putPlatformBackend({
        name: backend.name,
        enabled,
        disabled_reason: enabled ? null : reason.trim(),
      }),
    onSuccess: () => {
      setAsking(false);
      setReason("");
      void client.invalidateQueries({ queryKey: ["backends"] });
    },
  });
  const refused =
    change.error instanceof ApiError && change.error.status === 403;
  const conformance = backend.conformance;
  const hasConformance = conformance?.total != null;
  return (
    <li data-testid={`backend-${backend.name}`} className="space-y-1">
      <div className="flex flex-wrap items-center gap-2">
        <StateBadge
          state={backend.enabled ? "ok" : "disabled"}
          display={
            backend.enabled
              ? t("admin.proxy.enabled")
              : t("admin.platform.disabled")
          }
          kind={backend.enabled ? "terminal" : "blocked"}
        />
        <span className="font-mono">{backend.name}</span>
        <span className="text-ink-muted">{backend.version ?? ""}</span>
        {!asking && (
          <Button
            size="sm"
            aria-label={t(
              backend.enabled
                ? "admin.platform.disableWho"
                : "admin.platform.enableWho",
              { name: backend.name },
            )}
            onClick={() =>
              backend.enabled ? setAsking(true) : change.mutate(true)
            }
            disabled={change.isPending}
          >
            {backend.enabled
              ? t("admin.platform.disable")
              : t("admin.platform.enable")}
          </Button>
        )}
      </div>
      {backend.capabilities.length > 0 && (
        <p className="text-ink-muted">
          {t("admin.platform.capabilities", {
            list: backend.capabilities.join(", "),
          })}
        </p>
      )}
      {hasConformance && (
        <p className="text-ink-muted">
          {t("admin.platform.conformance", {
            passed: conformance.passed ?? 0,
            total: conformance.total ?? 0,
          })}
          {conformance.last_run_at
            ? t("admin.platform.lastRun", { date: conformance.last_run_at })
            : ""}
          {conformance.report_url && (
            <>
              {" "}
              <a className="underline" href={conformance.report_url}>
                {t("admin.platform.report")}
              </a>
            </>
          )}
          {(conformance.failures?.length ?? 0) > 0 && (
            <>
              {" "}
              {t("admin.platform.failures", {
                list: conformance.failures?.join(", ") ?? "",
              })}
            </>
          )}
        </p>
      )}
      {!backend.enabled && backend.disabled_reason && (
        <p className="text-ink-muted">
          {t("admin.platform.disabledBecause", {
            reason: backend.disabled_reason,
          })}
        </p>
      )}
      {asking && (
        <form
          className="flex flex-wrap items-end gap-2"
          onSubmit={(event) => {
            event.preventDefault();
            if (reason.trim()) change.mutate(false);
          }}
        >
          <Field
            label={t("admin.platform.whyDisable", { name: backend.name })}
            className="min-w-48 flex-1"
          >
            {(p) => (
              <Input
                {...p}
                value={reason}
                onChange={(e) => setReason(e.target.value)}
              />
            )}
          </Field>
          <Button
            type="submit"
            tone="primary"
            size="sm"
            disabled={!reason.trim() || change.isPending}
          >
            {t("admin.platform.confirmDisable")}
          </Button>
          <Button size="sm" onClick={() => setAsking(false)}>
            {t("admin.openTokens.cancel")}
          </Button>
        </form>
      )}
      {change.isError && (
        <Alert tone="danger">
          {refused
            ? t("admin.platform.onlyPlatformAdmin")
            : t("admin.platform.couldNotSave", {
                reason: change.error.message,
              })}
        </Alert>
      )}
    </li>
  );
}
