// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery } from "@tanstack/react-query";
import { ExternalLink } from "lucide-react";
import { Extrait } from "@/components/integrations/panel";
import { Card, Code } from "@/components/ui";
import { richMessage } from "@/components/admin/rich-message";
import { api } from "@/lib/api";
import { useMessages } from "@/lib/i18n";
import {
  COMPOSE,
  composeFile,
  composeInstall,
  composePolicy,
  cosignDigest,
  helmInstall,
  helmValues,
  OUTPOST_CHART,
  operatorGuideUrl,
  outpostEnv,
  outpostImage,
  releaseOf,
  systemdUnit,
} from "@/lib/outpost-install";
import type { Outpost } from "@/lib/types";

/** The release the platform runs, read from `GET /edition` (shared with the top bar through the cache). */
export function usePlatformRelease(): string | null {
  const edition = useQuery({
    queryKey: ["edition"],
    queryFn: () => api.edition(),
    staleTime: Infinity,
    retry: false,
  });
  return releaseOf(edition.data?.version);
}

/**
 * How to install the outpost's daemon, before a token is issued (OR-1204-19): what the release
 * publishes (an image and a chart, nothing else), the policy file or the chart's values with this
 * outpost's door and keys filled in, the install commands, and the operator's guide. A token lives 15
 * minutes: the daemon is installed first, and the enrolment card below hands the token to it.
 */
export function InstallOutpost({
  outpost,
  release,
}: {
  outpost: Outpost;
  release: string | null;
}) {
  const { t } = useMessages();
  const enrolled = outpost.instances.active + outpost.instances.pending > 0;
  return (
    <Card title={t("admin.install.title")} data-testid="outpost-install">
      <details open={!enrolled} className="space-y-3 text-sm">
        <summary className="cursor-pointer text-ink-muted">
          {enrolled ? t("admin.install.again") : t("admin.install.summary")}
        </summary>
        <div className="mt-3 space-y-4">
          <p className="text-ink-muted">
            {richMessage(t("admin.install.intro"), {
              program: <Code>tranibor-outpost</Code>,
            })}
          </p>
          <dl
            className="grid gap-x-4 gap-y-1 sm:grid-cols-[auto_1fr]"
            data-testid="outpost-install-artefacts"
          >
            <dt className="text-ink-muted">{t("admin.install.image")}</dt>
            <dd>
              <code className="break-all font-mono text-xs">
                {outpostImage(release)}
              </code>
            </dd>
            <dt className="text-ink-muted">{t("admin.install.chart")}</dt>
            <dd>
              <code className="break-all font-mono text-xs">
                {OUTPOST_CHART}
              </code>{" "}
              <span className="text-xs text-ink-muted">
                {release
                  ? t("admin.install.chartVersion", { version: release })
                  : t("admin.install.notARelease")}
              </span>
            </dd>
          </dl>
          <p className="text-xs text-ink-muted">{t("admin.install.noBinary")}</p>

          <section className="space-y-2" data-testid="outpost-install-helm">
            <h3 className="font-medium">{t("admin.install.helmTitle")}</h3>
            <p>{t("admin.install.helmValues")}</p>
            <Extrait
              code={helmValues(
                outpost.slug,
                outpost.control_plane,
                outpost.door_keys,
              )}
              testId="outpost-install-values"
            />
            <p>{t("admin.install.helmInstall")}</p>
            <Extrait
              code={helmInstall(outpost.slug, release)}
              testId="outpost-install-helm-command"
            />
          </section>

          <section className="space-y-2" data-testid="outpost-install-docker">
            <h3 className="font-medium">{t("admin.install.dockerTitle")}</h3>
            <p className="text-xs text-ink-muted">
              {t("admin.install.dockerSupported")}
            </p>
            <p>{t("admin.install.dockerDirectory")}</p>
            <Extrait code={composeInstall()} testId="outpost-install-directory" />
            <p>
              {richMessage(t("admin.install.dockerCompose"), {
                file: <Code>{`${COMPOSE.directory}/compose.yaml`}</Code>,
              })}
            </p>
            <details data-testid="outpost-install-compose-file">
              <summary className="cursor-pointer text-xs text-ink-muted">
                {t("admin.install.show", { file: "compose.yaml" })}
              </summary>
              <Extrait code={composeFile()} testId="outpost-install-compose" />
            </details>
            <p>
              {richMessage(t("admin.install.dockerPolicy"), {
                file: <Code>{COMPOSE.policy_file}</Code>,
              })}
            </p>
            <Extrait
              code={composePolicy(outpost.control_plane, outpost.door_keys)}
              testId="outpost-install-policy"
            />
            <p>
              {richMessage(t("admin.install.dockerDigest"), {
                file: <Code>{`${COMPOSE.directory}/outpost.env`}</Code>,
              })}
            </p>
            <Extrait code={cosignDigest(release)} testId="outpost-install-cosign" />
            <Extrait code={outpostEnv(release)} testId="outpost-install-env" />
            <p>
              {richMessage(t("admin.install.dockerUnit"), {
                file: (
                  <Code>{`${COMPOSE.unit_dir}/${COMPOSE.unit}.service`}</Code>
                ),
              })}
            </p>
            <details data-testid="outpost-install-unit-file">
              <summary className="cursor-pointer text-xs text-ink-muted">
                {t("admin.install.show", { file: `${COMPOSE.unit}.service` })}
              </summary>
              <Extrait code={systemdUnit()} testId="outpost-install-unit" />
            </details>
          </section>

          <p>{t("admin.install.next")}</p>
          <a
            href={operatorGuideUrl(release)}
            target="_blank"
            rel="noreferrer"
            className="inline-flex items-center gap-1 text-xs"
            data-testid="outpost-install-guide"
          >
            {t("admin.install.guide")}
            <ExternalLink aria-hidden className="size-3" strokeWidth={1.75} />
            <span className="sr-only">, {t("partsA.docsLink.newTab")}</span>
          </a>
        </div>
      </details>
    </Card>
  );
}
