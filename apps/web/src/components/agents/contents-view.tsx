// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState, type ReactNode } from "react";
import { CopyButton } from "@/components/ask/message-actions";
import {
  RemoteDefinition,
  a2aOf,
} from "@/components/remote/remote-definition";
import { SkillPreview, SkillRaw } from "@/components/skills/skill-contents";
import {
  Badge,
  Card,
  Field,
  Select,
  Tabs,
  tabClasses,
} from "@/components/ui";
import {
  currentVersion,
  sortedVersions,
  versionOf,
} from "@/lib/agent-versions";
import { ApiError, api } from "@/lib/api";
import { useMessages } from "@/lib/i18n";
import { languageLine } from "@/lib/language";
import { toolsLabel } from "@/lib/mcp-tools";
import { orgConnectorHref } from "@/lib/connector-link";
import { skillHref } from "@/lib/skill-slug";
import type {
  Agent,
  AgentEvalCase,
  AgentSpec,
  PluginProfile,
} from "@/lib/types";
import { toYaml } from "@/lib/yaml-dump";
import { CodeRuntimeRow } from "./definition-view";
import { RuntimeRow } from "./runtime-row";
import { toolSources } from "./spec-summary";

/**
 * The Contents tab of an agent (S90-23): everything one version is made of, as text a person reads and
 * copies, read-only. Its instructions whole, the files of the skills it binds (through the skill's own
 * viewer, at the version it pins), what its code and its MCP servers run and the tools each offers, its
 * eval cases, and its whole spec as YAML. Never what a run was sent: no prompt is stored (ADR 0015,
 * ADR 0141 §5), so this shows the template, not a rendering.
 */

type MCPServer = NonNullable<AgentSpec["mcp_servers"]>[number];

const here = (slug: string, query: string) => `/agents/${slug}?${query}`;

function Row({ label, children }: { label: string; children: ReactNode }) {
  return (
    <>
      <dt className="text-xs text-ink-muted">{label}</dt>
      <dd className="min-w-0 text-sm">{children}</dd>
    </>
  );
}

/** A block of text as written, with its copy button. */
function TextBlock({
  text,
  label,
  copy,
  testId,
}: {
  text: string;
  label: string;
  copy: string;
  testId: string;
}) {
  return (
    <div className="relative">
      <div className="absolute right-1 top-1">
        <CopyButton text={text} label={copy} />
      </div>
      <pre
        aria-label={label}
        data-testid={testId}
        data-verbatim
        className="max-h-[70vh] overflow-auto whitespace-pre-wrap break-words rounded bg-surface-muted p-3 pr-10 font-mono text-xs"
      >
        {text}
      </pre>
    </div>
  );
}

function reasonOf(error: unknown): string {
  if (error instanceof ApiError)
    return error.status === 404 || error.status === 403
      ? `HTTP ${error.status}`
      : error.message;
  return String(error);
}

/** One skill the version binds: its files at the version it pins, else at the skill's current one. */
function SkillContents({
  org,
  slug,
  pinned,
}: {
  org: string;
  slug: string;
  pinned: number | null;
}) {
  const { t } = useMessages();
  const skill = useQuery({
    queryKey: ["skill", org, slug],
    queryFn: () => api.skill(org, slug),
    enabled: pinned === null,
    retry: false,
  });
  const number = pinned ?? skill.data?.latest_version ?? null;
  const version = useQuery({
    queryKey: ["skill-version", org, slug, number],
    queryFn: () => api.skillVersion(org, slug, number ?? 1),
    enabled: number !== null,
    retry: false,
  });
  const [mode, setMode] = useState<"raw" | "preview">("raw");
  const [picked, setPicked] = useState<string | null>(null);
  const error = skill.error ?? version.error;
  return (
    <section
      className="space-y-2 border-t border-line pt-3 first:border-t-0 first:pt-0"
      aria-label={slug}
      data-testid={`contents-skill-${slug}`}
    >
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <p className="text-sm">
          <Link href={skillHref(slug)} className="font-mono underline">
            {slug}
          </Link>{" "}
          {number !== null && (
            <span className="text-xs text-ink-muted" data-testid="skill-version-note">
              {pinned !== null
                ? t("agents.contents.skillPinned", { version: number })
                : t("agents.contents.skillUnpinned", { version: number })}
            </span>
          )}
        </p>
        {version.data && (
          <Tabs aria-label={t("agents.skill.mode")} className="gap-4">
            {(["raw", "preview"] as const).map((each) => (
              <button
                key={each}
                type="button"
                aria-pressed={mode === each}
                className={tabClasses(mode === each)}
                onClick={() => setMode(each)}
              >
                {t(each === "preview" ? "agents.skill.preview" : "agents.skill.raw")}
              </button>
            ))}
          </Tabs>
        )}
      </div>
      {error ? (
        <p className="text-sm text-ink-muted" data-testid="skill-unreadable">
          {t("agents.contents.skillUnreadable", { reason: reasonOf(error) })}
        </p>
      ) : !version.data ? (
        <p className="text-sm text-ink-muted">{t("agents.skill.readingFiles")}</p>
      ) : mode === "raw" ? (
        <SkillRaw
          files={version.data.files ?? {}}
          selected={picked}
          onSelect={setPicked}
        />
      ) : (
        <SkillPreview
          files={version.data.files ?? {}}
          onOpen={(path) => {
            setPicked(path);
            setMode("raw");
          }}
        />
      )}
    </section>
  );
}

function ToolNames({ names }: { names: string[] }) {
  const { t } = useMessages();
  return names.length === 0 ? (
    <span className="text-ink-muted">{t("agents.contents.noOperation")}</span>
  ) : (
    <span className="font-mono text-xs">{names.join(", ")}</span>
  );
}

/** An MCP server the version names as a connector: what the platform reaches and what it offers. */
function ConnectorContents({ org, server }: { org: string; server: MCPServer }) {
  const { t } = useMessages();
  const name = server.connector!;
  const connector = useQuery({
    queryKey: ["org-connector", org, name],
    queryFn: () => api.orgConnector(org, name),
    retry: false,
  });
  const c = connector.data;
  return (
    <li className="space-y-1" data-testid={`contents-server-${name}`}>
      <Link href={orgConnectorHref(name)} className="font-mono text-sm underline">
        {name}
      </Link>
      {connector.error ? (
        <p className="text-sm text-ink-muted" data-testid="connector-unreadable">
          {t("agents.contents.connectorUnreadable", {
            reason: reasonOf(connector.error),
          })}
        </p>
      ) : (
        <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1">
          {c && (
            <Row label={t("agents.contents.connectorType")}>
              <span className="font-mono text-xs">
                {c.kind} · {c.type}
              </span>
            </Row>
          )}
          {c?.server && (
            <Row label={t("agents.contents.pluginServer")}>
              <span data-testid="connector-plugin-server">
                {t("agents.contents.pluginServerValue", {
                  server: c.server.server,
                  plugin: c.server.plugin,
                  version: c.server.version,
                })}
              </span>
            </Row>
          )}
          {c?.url && (
            <Row label={t("agents.contents.address")}>
              <span className="break-all font-mono text-xs" data-testid="connector-url">
                {c.url}
              </span>
            </Row>
          )}
          {c?.auth_mode && (
            <Row label={t("agents.contents.signIn")}>
              <span className="font-mono text-xs">{c.auth_mode}</span>
            </Row>
          )}
          <Row label={t("agents.contents.granted")}>
            <span className="font-mono text-xs">{toolsLabel(server.tools)}</span>
          </Row>
          {c && (
            <Row label={t("agents.contents.offered")}>
              <span data-testid="connector-operations">
                <ToolNames
                  names={(c.operations ?? []).map((o) => `${o.name} (${o.access})`)}
                />
              </span>
            </Row>
          )}
        </dl>
      )}
    </li>
  );
}

/** An MCP server the version names by a plugin's profile (ADR 0224): who declares it, who implements it. */
function ProfileContents({
  server,
  profiles,
}: {
  server: MCPServer;
  profiles: PluginProfile[] | undefined;
}) {
  const { t } = useMessages();
  const name = server.profile!;
  const profile = profiles?.find((p) => p.profile === name);
  return (
    <li className="space-y-1" data-testid={`contents-profile-${name}`}>
      <p className="font-mono text-sm">{name}</p>
      <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1">
        {profiles && !profile && (
          <Row label={t("agents.contents.profile")}>
            <span className="text-ink-muted">{t("agents.contents.profileUnknown")}</span>
          </Row>
        )}
        {profile && (
          <>
            <Row label={t("agents.contents.profile")}>
              {t("agents.contents.profileDeclaredBy", { plugin: profile.plugin })}
              {profile.description && (
                <span className="block text-xs text-ink-muted">{profile.description}</span>
              )}
            </Row>
            <Row label={t("agents.contents.implementedBy")}>
              <ul data-testid="profile-implementations">
                {profile.implementations.map((i) => (
                  <li key={`${i.plugin}/${i.server}`} className="font-mono text-xs">
                    {i.plugin}/{i.server}
                    {i.instances.length > 0 &&
                      ` (${i.instances.map((x) => x.name).join(", ")})`}
                  </li>
                ))}
              </ul>
            </Row>
          </>
        )}
        <Row label={t("agents.contents.granted")}>
          <span className="font-mono text-xs">{toolsLabel(server.tools)}</span>
        </Row>
        {profile && (
          <Row label={t("agents.contents.offered")}>
            <ToolNames names={profile.tools.map((x) => `${x.name} (${x.access})`)} />
          </Row>
        )}
      </dl>
    </li>
  );
}

/** What the version's code runs, and what each tool source and MCP server it names is. */
function CodeAndTools({
  org,
  spec,
}: {
  org: string;
  spec: AgentSpec;
}) {
  const { t } = useMessages();
  const servers = spec.mcp_servers ?? [];
  const anyProfile = servers.some((s) => s.connector === undefined && s.profile);
  const profiles = useQuery({
    queryKey: ["plugin-profiles", org],
    queryFn: () => api.pluginProfiles(org),
    enabled: anyProfile,
    retry: false,
  });
  const runtime = spec.runtime;
  return (
    <Card title={t("agents.contents.code")} data-testid="contents-code">
      <div className="space-y-4">
        <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1.5">
          {runtime?.kind === "code" ? (
            <Row label={t("agents.definition.runtime")}>
              <CodeRuntimeRow runtime={runtime} />
            </Row>
          ) : runtime?.kind === "prompt" ||
            runtime?.kind === "voice" ||
            runtime?.kind === "hosted" ? (
            <Row label={t("agents.definition.runtime")}>
              <RuntimeRow runtime={runtime} />
            </Row>
          ) : (
            <Row label={t("agents.definition.backend")}>
              <span className="font-mono">
                {spec.backend ?? t("agents.definition.theProjects")}
              </span>
            </Row>
          )}
          {toolSources(spec, t).map((source) => (
            <Row key={source.id} label={source.label}>
              {source.named === null ? (
                <span className="text-ink-muted">{t("agents.inherited")}</span>
              ) : source.named.length === 0 ? (
                t("agents.definition.closed")
              ) : (
                <span className="font-mono text-xs">{source.named.join(", ")}</span>
              )}
            </Row>
          ))}
        </dl>
        <div className="space-y-2">
          <h3 className="text-sm font-semibold text-ink">
            {t("agents.composition.mcpServers")}
          </h3>
          {servers.length === 0 ? (
            <p className="text-sm text-ink-muted">{t("agents.contents.noServer")}</p>
          ) : (
            <ul className="space-y-3">
              {servers.map((s) =>
                s.connector !== undefined ? (
                  <ConnectorContents key={`c:${s.connector}`} org={org} server={s} />
                ) : (
                  <ProfileContents
                    key={`p:${s.profile}`}
                    server={s}
                    profiles={profiles.data?.items}
                  />
                ),
              )}
            </ul>
          )}
        </div>
      </div>
    </Card>
  );
}

function List({ values }: { values: string[] }) {
  return (
    <ul className="list-disc pl-5">
      {values.map((v, n) => (
        <li key={n} className="font-mono text-xs" data-verbatim>
          {v}
        </li>
      ))}
    </ul>
  );
}

/** One eval case: its input as written and what the output must and must not hold. */
function EvalCase({ c }: { c: AgentEvalCase }) {
  const { t } = useMessages();
  return (
    <li className="space-y-1.5 border-t border-line pt-3 first:border-t-0 first:pt-0" data-testid="contents-eval">
      <p className="flex flex-wrap items-center gap-2 text-sm font-medium">
        <span data-verbatim>{c.name}</span>
        {c.live && <Badge tone="accent">{t("agents.contents.live")}</Badge>}
      </p>
      <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1">
        {c.input && (
          <Row label={t("agents.contents.input")}>
            <pre className="whitespace-pre-wrap break-words rounded bg-surface-muted p-2 font-mono text-xs" data-verbatim>
              {toYaml(c.input)}
            </pre>
          </Row>
        )}
        {(c.must_contain ?? []).length > 0 && (
          <Row label={t("agents.contents.mustContain")}>
            <List values={c.must_contain ?? []} />
          </Row>
        )}
        {(c.must_not_contain ?? []).length > 0 && (
          <Row label={t("agents.contents.mustNotContain")}>
            <List values={c.must_not_contain ?? []} />
          </Row>
        )}
        {c.expect_status && (
          <Row label={t("agents.contents.expectStatus")}>
            <span className="font-mono text-xs">{c.expect_status}</span>
          </Row>
        )}
        {c.max_cost_usd != null && (
          <Row label={t("agents.contents.maxCost")}>
            <span className="font-mono text-xs">{c.max_cost_usd}</span>
          </Row>
        )}
      </dl>
    </li>
  );
}

export function AgentContents({
  org,
  agent,
  version,
}: {
  org: string;
  agent: Agent;
  version: number | null;
}) {
  const { t } = useMessages();
  const router = useRouter();
  const current = currentVersion(agent);
  const shown =
    (version != null ? versionOf(agent, version) : undefined) ??
    versionOf(agent, current) ??
    sortedVersions(agent)[0];
  if (!shown)
    return <p className="text-sm text-ink-muted">{t("agents.history.noVersion")}</p>;
  const spec: AgentSpec = shown.spec ?? {};
  const remote = agent.kind === "remote" && a2aOf(spec) !== undefined;
  const instructions = spec.instructions ?? "";
  const lines = instructions === "" ? 0 : instructions.split("\n").length;
  const skills = spec.skills ?? [];
  const evals = spec.evals ?? [];
  const yaml = toYaml(spec);
  return (
    <div className="space-y-4" data-testid="agent-contents">
      <Card>
        <div className="flex flex-wrap items-end justify-between gap-3">
          <div className="space-y-1">
            <p className="flex flex-wrap items-baseline gap-2">
              <span className="font-mono text-lg font-semibold">v{shown.version}</span>
              {shown.version === current ? (
                <Badge tone="ok">{t("agents.history.current")}</Badge>
              ) : (
                <Badge tone="neutral">{t("agents.definition.older")}</Badge>
              )}
            </p>
            <p className="max-w-3xl text-sm text-ink-muted" data-testid="contents-intro">
              {t("agents.contents.intro")}
            </p>
          </div>
          {sortedVersions(agent).length > 1 && (
            <Field label={t("agents.definition.version")}>
              {(props) => (
                <Select
                  {...props}
                  value={shown.version}
                  onChange={(e) => {
                    const n = Number(e.target.value);
                    router.push(
                      here(
                        agent.slug,
                        n === current ? "tab=contents" : `tab=contents&version=${n}`,
                      ),
                    );
                  }}
                >
                  {sortedVersions(agent).map((v) => (
                    <option key={v.version} value={v.version}>
                      {`v${v.version}${v.version === current ? ` — ${t("agents.history.current")}` : ""}`}
                    </option>
                  ))}
                </Select>
              )}
            </Field>
          )}
        </div>
      </Card>

      {remote ? (
        <>
          <p className="text-sm text-ink-muted" data-testid="contents-remote">
            {t("agents.contents.remoteNote")}
          </p>
          <RemoteDefinition spec={spec} version={shown.version} />
        </>
      ) : (
        <>
          <Card
            title={t("agents.definition.instructions")}
            action={
              <span className="text-xs text-ink-muted">
                {lines === 0
                  ? t("agents.summary.none")
                  : lines === 1
                    ? t("agents.definition.linesOne")
                    : t("agents.definition.linesMany", { count: lines })}
              </span>
            }
            data-testid="contents-instructions"
          >
            <div className="space-y-2">
              {instructions === "" ? (
                <p className="text-sm text-ink-muted">
                  {t("agents.definition.noInstructions")}
                </p>
              ) : (
                <TextBlock
                  text={instructions}
                  label={t("agents.definition.instructions")}
                  copy={t("agents.contents.copyInstructions")}
                  testId="contents-instructions-text"
                />
              )}
              <p className="text-xs text-ink-muted">
                {t("agents.definition.outputLanguage")}{" "}
                <span data-testid="contents-language">{languageLine(spec)}</span>
              </p>
            </div>
          </Card>

          <Card title={t("agents.composition.skills")} data-testid="contents-skills">
            {skills.length === 0 ? (
              <p className="text-sm text-ink-muted">{t("agents.contents.noSkill")}</p>
            ) : (
              <div className="space-y-3">
                {skills.map((s) => (
                  <SkillContents
                    key={s.slug}
                    org={org}
                    slug={s.slug}
                    pinned={s.version ?? null}
                  />
                ))}
              </div>
            )}
          </Card>

          <CodeAndTools org={org} spec={spec} />

          <Card title={t("agents.definition.evalSuite")} data-testid="contents-evals">
            {evals.length === 0 ? (
              <p className="text-sm text-ink-muted">{t("agents.definition.noCase")}</p>
            ) : (
              <ul className="space-y-3">
                {evals.map((c) => (
                  <EvalCase key={c.name} c={c} />
                ))}
              </ul>
            )}
          </Card>
        </>
      )}

      <Card title={t("agents.contents.source")} data-testid="contents-source">
        <div className="space-y-2">
          <p className="text-xs text-ink-muted">
            {t("agents.contents.sourceNote", { version: shown.version })}
          </p>
          <TextBlock
            text={yaml}
            label={t("agents.contents.source")}
            copy={t("agents.contents.copySource")}
            testId="contents-source-text"
          />
        </div>
      </Card>
    </div>
  );
}
