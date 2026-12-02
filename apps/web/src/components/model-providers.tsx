// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useState } from "react";
import { ConfirmedGesture } from "@/components/confirmed-gesture";
import { ProviderLogo } from "@/components/provider-logo";
import { Badge, Button, Card, ErrorNote, Field, Input, ReadState, Select } from "@/components/ui";
import { api, ApiError } from "@/lib/api";
import { useSession } from "@/lib/session";
import type { ModelProvider, ModelProviderCreate, ModelProviderKind, ModelProviderStatus } from "@/lib/types";

/** What each kind is, said where it is picked (ADR 0258 §3). `direct` is refused in staging and production. */
const KINDS: Array<{ value: ModelProviderKind; label: string; note: string }> = [
  { value: "litellm", label: "LiteLLM gateway", note: "A LiteLLM proxy: a key per run, a hard budget, the spend read back." },
  { value: "openai-compatible", label: "OpenAI-compatible gateway", note: "Any gateway that lists /v1/models. Budgets are held by Tranibor only." },
  { value: "openrouter", label: "OpenRouter", note: "Enter a management key: Tranibor creates a key per run with a credit limit. The host is fixed." },
  { value: "direct", label: "Direct vendor API", note: "No intermediary. Refused in staging and production." },
];

const STATUS: Record<ModelProviderStatus, { label: string; tone: "ok" | "danger" | "warn" | "neutral" }> = {
  ok: { label: "Working", tone: "ok" },
  error: { label: "Last test failed", tone: "danger" },
  no_key: { label: "No key", tone: "warn" },
  disabled: { label: "Disabled", tone: "warn" },
  untested: { label: "Not tested", tone: "neutral" },
};

const message = (cause: unknown) => (cause instanceof Error ? cause.message : "Refused");
const when = (iso?: string | null) => (iso ? new Date(iso).toLocaleString() : "never");

/** The address a provider is reached at: the host its kind fixes, or the one typed. */
const address = (p: ModelProvider) => p.base_url ?? p.egress_host ?? "known to the platform administrators";

/** Where a provider is read and written: an organisation's, or the platform's (ADR 0258 §2). */
function useLevel(level: "organisation" | "platform", org: string) {
  const platform = level === "platform";
  return {
    key: platform ? ["providers", "platform"] : ["providers", org],
    list: () => (platform ? api.platformProviders() : api.orgProviders(org)),
    create: (b: ModelProviderCreate) => (platform ? api.createPlatformProvider(b) : api.createOrgProvider(org, b)),
    update: (n: string, b: { enabled: boolean }) => (platform ? api.updatePlatformProvider(n, b) : api.updateOrgProvider(org, n, b)),
    remove: (n: string) => (platform ? api.deletePlatformProvider(n) : api.deleteOrgProvider(org, n)),
    setKey: (n: string, v: string) => (platform ? api.setPlatformProviderKey(n, v) : api.setOrgProviderKey(org, n, v)),
    clearKey: (n: string) => (platform ? api.clearPlatformProviderKey(n) : api.clearOrgProviderKey(org, n)),
    test: (n: string) => (platform ? api.testPlatformProvider(n) : api.testOrgProvider(org, n)),
  };
}

/**
 * Models > Providers (ADR 0258, D6): where a model provider is added, its key typed, tested and removed.
 * The key is write-only (ADR 0058): the field never holds the stored one, only that it is set. The
 * platform's providers are listed beside the organisation's, and only a platform administrator edits them.
 */
export function ModelProvidersPanel() {
  const { org, orgs } = useSession();
  const canEdit = (orgs ?? []).find((o) => o.slug === org)?.role === "org_admin";
  // The platform's own providers: the call answers 403 for anyone but a platform administrator.
  const platform = useQuery({ queryKey: ["providers", "platform"], queryFn: () => api.platformProviders(), retry: false });
  return (
    <div className="space-y-6">
      <ProviderCard level="organisation" org={org} canEdit={canEdit} title={`Providers of ${org}`} />
      {platform.data && <ProviderCard level="platform" org={org} canEdit title="Platform providers" />}
    </div>
  );
}

function ProviderCard({ level, org, canEdit, title }: { level: "organisation" | "platform"; org: string; canEdit: boolean; title: string }) {
  const client = useQueryClient();
  const at = useLevel(level, org);
  const list = useQuery({ queryKey: at.key, queryFn: at.list, retry: false });
  const [error, setError] = useState<string | null>(null);
  const [needsHost, setNeedsHost] = useState(false);

  async function act(gesture: () => Promise<unknown>) {
    setError(null);
    try {
      await gesture();
      await client.invalidateQueries({ queryKey: ["providers"] });
      await client.invalidateQueries({ queryKey: ["model-catalogue"] });
    } catch (cause) {
      setError(message(cause));
      throw cause;
    }
  }

  if (list.error || !list.data) return <ReadState lecture={list} quoi="the model providers" />;
  // An organisation sees the platform's providers in its own list: they are shown, never edited, here.
  const items = list.data.items.filter((p) => p.level === level || level === "organisation");
  return (
    <Card title={title} data-testid={`providers-${level}`}>
      <div className="space-y-4 text-sm">
        {level === "organisation" && (
          <p className="text-ink-muted">
            Several providers can serve the same organisation. A model runs through the provider its catalogue entry names, and never falls to another.
            Keys are typed once, sealed, and never shown again.
          </p>
        )}
        {items.length === 0 && <p className="text-ink-muted">No provider yet.</p>}
        <ul className="divide-y divide-line">
          {items.map((p) => (
            <Row key={`${p.level}/${p.name}`} provider={p} editable={canEdit && p.level === level} at={at} act={act} />
          ))}
        </ul>
        {canEdit && (
          <AddForm
            at={at}
            act={act}
            onEgress={(missing) => setNeedsHost(missing)}
          />
        )}
        {needsHost && (
          <ErrorNote>
            This provider&apos;s host is not open yet. <Link href="/admin/egress">Open it in Network</Link>, then add the provider again.
          </ErrorNote>
        )}
        {error && !needsHost && <ErrorNote>{error}</ErrorNote>}
      </div>
    </Card>
  );
}

type Level = ReturnType<typeof useLevel>;

function Row({ provider: p, editable, at, act }: { provider: ModelProvider; editable: boolean; at: Level; act: (g: () => Promise<unknown>) => Promise<void> }) {
  const [secret, setSecret] = useState("");
  const [result, setResult] = useState<string | null>(null);
  const status = STATUS[p.status];
  const kind = KINDS.find((k) => k.value === p.kind);

  async function test() {
    setResult(null);
    await act(async () => {
      const out = await at.test(p.name);
      setResult(out.ok ? `ok: ${out.model_count ?? 0} models, ${out.latency_ms ?? "?"} ms` : `failed: ${out.error ?? "no reason given"}`);
    }).catch(() => undefined);
  }

  return (
    <li className="space-y-2 py-3" data-testid={`provider-${p.name}`}>
      <div className="flex flex-wrap items-center gap-2">
        <ProviderLogo provider={p.kind === "openrouter" ? "openrouter" : p.display_name || p.name} />
        <span className="font-medium" data-verbatim>
          {p.display_name || p.name}
        </span>
        <span className="font-mono text-xs text-ink-muted" data-verbatim>
          {p.name}
        </span>
        <Badge tone={status.tone} data-testid={`status-${p.name}`}>
          {status.label}
        </Badge>
        {p.level === "platform" && <Badge tone="neutral">Platform</Badge>}
      </div>
      <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 text-xs">
        <dt className="text-ink-muted">Kind</dt>
        <dd>{kind?.label ?? p.kind}</dd>
        <dt className="text-ink-muted">Address</dt>
        <dd className="break-all font-mono" data-verbatim>
          {address(p)}
        </dd>
        <dt className="text-ink-muted">Key</dt>
        <dd data-testid={`key-${p.name}`}>{p.key.set ? `set ${when(p.key.set_at)}${p.key.set_by ? ` by ${p.key.set_by}` : ""}` : "not set"}</dd>
        <dt className="text-ink-muted">Models</dt>
        <dd>{p.model_count ?? 0} in the catalogue</dd>
        {p.capabilities.length > 0 && (
          <>
            <dt className="text-ink-muted">Can</dt>
            <dd>{p.capabilities.join(", ")}</dd>
          </>
        )}
        {p.last_error && (
          <>
            <dt className="text-ink-muted">Last error</dt>
            <dd className="text-danger">{p.last_error}</dd>
          </>
        )}
      </dl>
      {p.kind !== "openrouter" && !p.capabilities.includes("hard_budget") && p.capabilities.length > 0 && (
        <p className="text-xs text-ink-muted">Budgets are enforced by Tranibor only: this provider cannot cap a key.</p>
      )}
      {editable && (
        <div className="flex flex-wrap items-end gap-2">
          <Field label={p.key.set ? "Replace the key" : "Key"} hint="Typed once, sealed, never shown again.">
            {(props) => <Input {...props} type="password" autoComplete="new-password" value={secret} onChange={(e) => setSecret(e.target.value)} />}
          </Field>
          <Button
            tone="primary"
            disabled={secret === ""}
            onClick={() => void act(async () => at.setKey(p.name, secret)).then(() => setSecret(""), () => undefined)}
          >
            Save key
          </Button>
          <Button onClick={() => void test()}>Test</Button>
          <Button onClick={() => void act(() => at.update(p.name, { enabled: !p.enabled })).catch(() => undefined)}>{p.enabled ? "Disable" : "Enable"}</Button>
          {p.key.set && (
            <ConfirmedGesture
              question="Remove this provider's key? Its models become unusable until a key is typed again."
              confirmer="Remove the key"
              action={() => act(() => at.clearKey(p.name))}
            >
              Remove key
            </ConfirmedGesture>
          )}
          <ConfirmedGesture
            tonDuBouton="danger"
            question={`Remove the provider ${p.name} and its sealed key? A provider that catalogue entries still name cannot be removed.`}
            confirmer="Remove the provider"
            action={() => act(() => at.remove(p.name))}
          >
            Remove
          </ConfirmedGesture>
        </div>
      )}
      {result && (
        <p className={result.startsWith("ok") ? "text-xs text-ok" : "text-xs text-danger"} role="status">
          {result}
        </p>
      )}
    </li>
  );
}

function AddForm({ at, act, onEgress }: { at: Level; act: (g: () => Promise<unknown>) => Promise<void>; onEgress: (missing: boolean) => void }) {
  const [name, setName] = useState("");
  const [kind, setKind] = useState<ModelProviderKind>("openrouter");
  const [displayName, setDisplayName] = useState("");
  const [baseUrl, setBaseUrl] = useState("");
  const needsUrl = kind !== "openrouter";
  const valid = /^[a-z0-9][a-z0-9-]{0,62}$/.test(name) && (!needsUrl || baseUrl.trim() !== "");

  async function add() {
    onEgress(false);
    try {
      await act(() =>
        at.create({
          name,
          kind,
          ...(displayName.trim() && { display_name: displayName.trim() }),
          ...(needsUrl && { base_url: baseUrl.trim() }),
        }),
      );
      setName("");
      setDisplayName("");
      setBaseUrl("");
    } catch (cause) {
      onEgress(cause instanceof ApiError && cause.problem.code === "egress_required");
    }
  }

  return (
    <div className="space-y-3 rounded border border-line p-3" data-testid="add-provider">
      <h3 className="font-medium">Add a provider</h3>
      <div className="grid gap-3 sm:grid-cols-2 [&>*]:min-w-0">
        <Field label="Kind" hint={KINDS.find((k) => k.value === kind)?.note}>
          {(props) => (
            <Select {...props} value={kind} onChange={(e) => setKind(e.target.value as ModelProviderKind)}>
              {KINDS.map((k) => (
                <option key={k.value} value={k.value}>
                  {k.label}
                </option>
              ))}
            </Select>
          )}
        </Field>
        <Field label="Name" hint="Lowercase letters, digits and dashes. Unique across the levels you see.">
          {(props) => <Input {...props} value={name} onChange={(e) => setName(e.target.value)} autoComplete="off" />}
        </Field>
        <Field label="Display name">
          {(props) => <Input {...props} value={displayName} onChange={(e) => setDisplayName(e.target.value)} autoComplete="off" />}
        </Field>
        {needsUrl && (
          <Field label="Base URL" hint="http or https, no credentials. The key is typed after, apart.">
            {(props) => <Input {...props} value={baseUrl} onChange={(e) => setBaseUrl(e.target.value)} placeholder="https://gateway.example.com" autoComplete="off" />}
          </Field>
        )}
      </div>
      <Button tone="primary" disabled={!valid} onClick={() => void add()}>
        Add the provider
      </Button>
    </div>
  );
}
