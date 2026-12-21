// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { ConfirmedGesture } from "@/components/confirmed-gesture";
import {
  KINDS,
  STATUS,
  address,
  kindLabel,
  providerCalls,
  providerHref,
  useCanEditProviders,
  usePlatformProviders,
  type Level,
} from "@/components/model-providers";
import { ProviderLogo } from "@/components/provider-logo";
import {
  Alert,
  Badge,
  Button,
  Card,
  Empty,
  ErrorNote,
  Field,
  Input,
  ReadState,
  Select,
} from "@/components/ui";
import { ApiError } from "@/lib/api";
import { useMessages } from "@/lib/i18n";
import { useSession } from "@/lib/session";
import type { ModelProvider, ModelProviderKind } from "@/lib/types";

const PROVIDERS_HREF = "/admin/models/providers";

const when = (iso: string | null | undefined, never: string) =>
  iso ? new Date(iso).toLocaleString() : never;

/**
 * One model provider (ADR 0258; OR-1204A, ADR 0265): its kind, address, key state, models and last error,
 * and — for whoever administers its level — its key typed, tested, removed, the provider enabled, disabled
 * or removed. The organisation's list holds the platform's providers too: one of them is edited here only
 * by a platform administrator.
 */
export function ProviderPanel({ name }: { name: string }) {
  const { org } = useSession();
  const { t } = useMessages();
  const canEditOrg = useCanEditProviders();
  const platform = usePlatformProviders();
  const orgCalls = providerCalls("organisation", org);
  const orgList = useQuery({ queryKey: orgCalls.key, queryFn: orgCalls.list, retry: false });
  const found =
    orgList.data?.items.find((p) => p.name === name) ??
    platform.data?.items.find((p) => p.name === name);
  if (!found) {
    if (orgList.error || !orgList.data || platform.isLoading)
      return <ReadState lecture={orgList} quoi={t("partsB.modelProviders.readWhat")} />;
    return (
      <Empty title={t("partsB.modelProviders.notFoundTitle")}>
        {t("partsB.modelProviders.notFound")}{" "}
        <Link href={PROVIDERS_HREF}>{t("partsB.modelProviders.back")}</Link>
      </Empty>
    );
  }
  const editable = found.level === "platform" ? Boolean(platform.data) : canEditOrg;
  return <ProviderView provider={found} editable={editable} org={org} />;
}

function ProviderView({
  provider: p,
  editable,
  org,
}: {
  provider: ModelProvider;
  editable: boolean;
  org: string;
}) {
  const { t } = useMessages();
  const client = useQueryClient();
  const router = useRouter();
  const at = providerCalls(p.level, org);
  const [secret, setSecret] = useState("");
  const [result, setResult] = useState<{ ok: boolean; text: string } | null>(null);
  const [error, setError] = useState<string | null>(null);
  const status = STATUS[p.status];

  async function refresh() {
    await client.invalidateQueries({ queryKey: ["providers"] });
    await client.invalidateQueries({ queryKey: ["model-catalogue"] });
  }

  async function act(gesture: () => Promise<unknown>) {
    setError(null);
    try {
      await gesture();
      await refresh();
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : t("partsB.modelProviders.refused"));
      throw cause;
    }
  }

  async function test() {
    setResult(null);
    await act(async () => {
      const out = await at.test(p.name);
      setResult(
        out.ok
          ? {
              ok: true,
              text: t("partsB.modelProviders.testOk", {
                count: out.model_count ?? 0,
                ms: out.latency_ms ?? "?",
              }),
            }
          : {
              ok: false,
              text: t("partsB.modelProviders.testFailed", {
                reason: out.error ?? t("partsB.modelProviders.noReason"),
              }),
            },
      );
    }).catch(() => undefined);
  }

  return (
    <div className="space-y-4">
      <p className="text-sm">
        <Link href={PROVIDERS_HREF}>{t("partsB.modelProviders.back")}</Link>
      </p>
      <Card
        title={p.display_name || p.name}
        verbatimTitle
        data-testid={`provider-page-${p.name}`}
        action={
          editable && (
            <ConfirmedGesture
              tonDuBouton="danger"
              question={t("partsB.modelProviders.removeQuestion", { names: p.name })}
              confirmer={t("partsB.modelProviders.removeConfirm")}
              action={async () => {
                await at.remove(p.name);
                await refresh();
                router.push(PROVIDERS_HREF);
              }}
            >
              {t("partsB.modelProviders.remove")}
            </ConfirmedGesture>
          )
        }
      >
        <div className="space-y-4 text-sm">
          <p className="flex flex-wrap items-center gap-2">
            <ProviderLogo provider={p.kind === "openrouter" ? "openrouter" : p.display_name || p.name} />
            <span className="font-mono text-xs text-ink-muted" data-verbatim>
              {p.name}
            </span>
            <Badge tone={status.tone} data-testid={`status-${p.name}`}>
              {t(status.label)}
            </Badge>
            {p.level === "platform" && <Badge tone="neutral">{t("partsB.modelProviders.platform")}</Badge>}
          </p>
          <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 text-xs">
            <dt className="text-ink-muted">{t("partsB.modelProviders.kind")}</dt>
            <dd>{kindLabel(t, p.kind)}</dd>
            <dt className="text-ink-muted">{t("partsB.modelProviders.address")}</dt>
            <dd className="break-all font-mono" data-verbatim>
              {address(t, p)}
            </dd>
            <dt className="text-ink-muted">{t("partsB.modelProviders.servedThrough")}</dt>
            <dd data-testid="served-through">
              {t(
                p.served_through === "gateway"
                  ? "partsB.modelProviders.servedGateway"
                  : "partsB.modelProviders.servedDirect",
              )}
            </dd>
            <dt className="text-ink-muted">{t("partsB.modelProviders.key")}</dt>
            <dd data-testid={`key-${p.name}`}>
              {p.key.set
                ? p.key.set_by
                  ? t("partsB.modelProviders.keySetBy", {
                      when: when(p.key.set_at, t("partsB.modelProviders.never")),
                      who: p.key.set_by,
                    })
                  : t("partsB.modelProviders.keySet", {
                      when: when(p.key.set_at, t("partsB.modelProviders.never")),
                    })
                : t("partsB.modelProviders.keyNotSet")}
            </dd>
            <dt className="text-ink-muted">{t("partsB.modelProviders.models")}</dt>
            <dd>{t("partsB.modelProviders.inCatalogue", { count: p.model_count ?? 0 })}</dd>
            {p.capabilities.length > 0 && (
              <>
                <dt className="text-ink-muted">{t("partsB.modelProviders.can")}</dt>
                <dd>{p.capabilities.join(", ")}</dd>
              </>
            )}
            {p.last_error && (
              <>
                <dt className="text-ink-muted">{t("partsB.modelProviders.lastError")}</dt>
                <dd className="text-danger-text">{p.last_error}</dd>
              </>
            )}
          </dl>
          {p.account && <AccountBlock account={p.account} />}
          {p.kind !== "openrouter" && !p.capabilities.includes("hard_budget") && p.capabilities.length > 0 && (
            <p className="text-xs text-ink-muted">{t("partsB.modelProviders.noHardBudget")}</p>
          )}
          {editable && (
            <div className="flex flex-wrap items-end gap-2">
              <Field
                label={t(p.key.set ? "partsB.modelProviders.replaceKey" : "partsB.modelProviders.key")}
                hint={t("partsB.modelProviders.keyHint")}
              >
                {(props) => (
                  <Input
                    {...props}
                    type="password"
                    autoComplete="new-password"
                    value={secret}
                    onChange={(e) => setSecret(e.target.value)}
                  />
                )}
              </Field>
              <Button
                tone="primary"
                disabled={secret === ""}
                onClick={() =>
                  void act(async () => at.setKey(p.name, secret)).then(
                    () => setSecret(""),
                    () => undefined,
                  )
                }
              >
                {t("partsB.modelProviders.saveKey")}
              </Button>
              <Button onClick={() => void test()}>{t("partsB.modelProviders.test")}</Button>
              <Button
                onClick={() =>
                  void act(() => at.update(p.name, { enabled: !p.enabled })).catch(() => undefined)
                }
              >
                {t(p.enabled ? "partsB.modelProviders.disable" : "partsB.modelProviders.enable")}
              </Button>
              {p.key.set && (
                <ConfirmedGesture
                  question={t("partsB.modelProviders.removeKeyQuestion")}
                  confirmer={t("partsB.modelProviders.removeKeyConfirm")}
                  action={() => act(() => at.clearKey(p.name))}
                >
                  {t("partsB.modelProviders.removeKey")}
                </ConfirmedGesture>
              )}
            </div>
          )}
          {result && (
            <p className={result.ok ? "text-xs text-ok" : "text-xs text-danger-text"} role="status">
              {result.text}
            </p>
          )}
          {error && <ErrorNote>{error}</ErrorNote>}
        </div>
      </Card>
    </div>
  );
}

/** What the provider says of the account behind the key (ADR 0350): a field it did not state says "Not stated". */
function AccountBlock({ account }: { account: NonNullable<ModelProvider["account"]> }) {
  const { t } = useMessages();
  const notStated = <span className="text-ink-muted">{t("partsB.libraryModels.notStated")}</span>;
  const yesNo = (value: boolean | null | undefined) =>
    value == null ? notStated : t(value ? "partsB.modelProviders.account.yes" : "partsB.modelProviders.account.no");
  return (
    <section className="space-y-2" aria-label={t("partsB.modelProviders.account.title")} data-testid="provider-account">
      <h3 className="text-sm font-semibold">{t("partsB.modelProviders.account.title")}</h3>
      <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 text-xs">
        <dt className="text-ink-muted">{t("partsB.modelProviders.account.freeTier")}</dt>
        <dd data-testid="account-free-tier">{yesNo(account.free_tier)}</dd>
        <dt className="text-ink-muted">{t("partsB.modelProviders.account.freePerDay")}</dt>
        <dd data-testid="account-free-per-day">
          {account.free_requests_per_day == null ? notStated : account.free_requests_per_day}
        </dd>
        <dt className="text-ink-muted">{t("partsB.modelProviders.account.trainFree")}</dt>
        <dd data-testid="account-train-free">{yesNo(account.training_allowed_free)}</dd>
        <dt className="text-ink-muted">{t("partsB.modelProviders.account.trainPaid")}</dt>
        <dd data-testid="account-train-paid">{yesNo(account.training_allowed_paid)}</dd>
      </dl>
      {account.training_allowed_free === true && (
        <Alert tone="warn">{t("partsB.modelProviders.account.warnFree")}</Alert>
      )}
      {account.training_allowed_paid === true && (
        <Alert tone="warn">{t("partsB.modelProviders.account.warnPaid")}</Alert>
      )}
    </section>
  );
}

/**
 * Add a model provider (OR-1204A, ADR 0265 §4): the creation page of the providers' list. A platform
 * administrator chooses its level; once declared, its page opens, where its key is typed and tested.
 */
export function NewProviderPanel() {
  const { org } = useSession();
  const { t } = useMessages();
  const client = useQueryClient();
  const router = useRouter();
  const canEditOrg = useCanEditProviders();
  const platform = usePlatformProviders();
  const platformAdmin = Boolean(platform.data);
  // Null until the administrator picks one: the default follows the session's role, which may still be
  // loading on the first render of a page opened directly (it was frozen at "platform" then, #2909).
  const [level, setLevel] = useState<Level | null>(null);
  const [name, setName] = useState("");
  const [kind, setKind] = useState<ModelProviderKind>("openrouter");
  const [displayName, setDisplayName] = useState("");
  const [baseUrl, setBaseUrl] = useState("");
  const [busy, setBusy] = useState(false);
  const [needsHost, setNeedsHost] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const needsUrl = kind !== "openrouter";
  const valid = /^[a-z0-9][a-z0-9-]{0,62}$/.test(name) && (!needsUrl || baseUrl.trim() !== "");
  const chosen: Level = platformAdmin ? (level ?? (canEditOrg ? "organisation" : "platform")) : "organisation";

  if (!canEditOrg && !platformAdmin) {
    if (platform.isLoading) return <ReadState lecture={platform} quoi={t("partsB.modelProviders.readWhat")} />;
    return <ErrorNote>{t("partsB.modelProviders.newForbidden")}</ErrorNote>;
  }

  async function add() {
    setBusy(true);
    setError(null);
    setNeedsHost(false);
    try {
      const created = await providerCalls(chosen, org).create({
        name,
        kind,
        ...(displayName.trim() && { display_name: displayName.trim() }),
        ...(needsUrl && { base_url: baseUrl.trim() }),
      });
      await client.invalidateQueries({ queryKey: ["providers"] });
      router.push(providerHref(created?.name ?? name));
    } catch (cause) {
      if (cause instanceof ApiError && cause.problem.code === "egress_required") setNeedsHost(true);
      else setError(cause instanceof Error ? cause.message : t("partsB.modelProviders.refused"));
      setBusy(false);
    }
  }

  return (
    <Card title={t("partsB.modelProviders.newTitle")}>
      <form
        className="space-y-3 text-sm"
        data-testid="add-provider"
        onSubmit={(event) => {
          event.preventDefault();
          if (valid && !busy) void add();
        }}
      >
        <div className="grid gap-3 sm:grid-cols-2 [&>*]:min-w-0">
          {platformAdmin && (
            <Field label={t("partsB.modelProviders.level")}>
              {(props) => (
                <Select {...props} value={chosen} onChange={(e) => setLevel(e.target.value as Level)}>
                  {canEditOrg && (
                    <option value="organisation">{t("partsB.modelProviders.levelOrg", { org })}</option>
                  )}
                  <option value="platform">{t("partsB.modelProviders.levelPlatform")}</option>
                </Select>
              )}
            </Field>
          )}
          <Field label={t("partsB.modelProviders.kind")} hint={t(KINDS.find((k) => k.value === kind)!.note)}>
            {(props) => (
              <Select {...props} value={kind} onChange={(e) => setKind(e.target.value as ModelProviderKind)}>
                {KINDS.map((k) => (
                  <option key={k.value} value={k.value}>
                    {t(k.label)}
                  </option>
                ))}
              </Select>
            )}
          </Field>
          <Field label={t("partsB.modelProviders.col.name")} hint={t("partsB.modelProviders.nameHint")}>
            {(props) => <Input {...props} value={name} onChange={(e) => setName(e.target.value)} autoComplete="off" />}
          </Field>
          <Field label={t("partsB.modelProviders.displayName")}>
            {(props) => (
              <Input {...props} value={displayName} onChange={(e) => setDisplayName(e.target.value)} autoComplete="off" />
            )}
          </Field>
          {needsUrl && (
            <Field label={t("partsB.modelProviders.baseUrl")} hint={t("partsB.modelProviders.baseUrlHint")}>
              {(props) => (
                <Input
                  {...props}
                  value={baseUrl}
                  onChange={(e) => setBaseUrl(e.target.value)}
                  placeholder="https://gateway.example.com"
                  autoComplete="off"
                />
              )}
            </Field>
          )}
        </div>
        <Button tone="primary" type="submit" disabled={!valid || busy}>
          {t("partsB.modelProviders.addIt")}
        </Button>
        {needsHost && (
          <ErrorNote>
            {t("partsB.modelProviders.egressBefore")}{" "}
            <Link href="/admin/egress">{t("partsB.modelProviders.egressLink")}</Link>
            {t("partsB.modelProviders.egressAfter")}
          </ErrorNote>
        )}
        {error && <ErrorNote>{error}</ErrorNote>}
        <p>
          <Link href={PROVIDERS_HREF}>{t("partsB.modelProviders.back")}</Link>
        </p>
      </form>
    </Card>
  );
}
