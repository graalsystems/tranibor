// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { DataTable, type DataColumn } from "@/components/data-table";
import {
  Alert,
  Badge,
  Button,
  Card,
  Field,
  Input,
  Lead,
  ReadState,
} from "@/components/ui";
import { api } from "@/lib/api";
import { useMessages } from "@/lib/i18n";
import {
  deploymentReadiness,
  OUTPOST_TONE,
  presence,
  refusalOf,
  stateLabel,
  type OutpostRefusal,
} from "@/lib/outposts";
import type { Outpost } from "@/lib/types";
import { RefusalNote } from "./refusal";

/** A slug as the API takes it: what connectors route by. */
const SLUG = /^[a-z0-9][a-z0-9-]{0,62}$/;

/** The page that creates an outpost (ADR 0265 §4). */
export const NEW_OUTPOST_HREF = "/admin/outposts/new";

/** An outpost's page. */
export const outpostHref = (slug: string) =>
  `/admin/outposts/${encodeURIComponent(slug)}`;

/**
 * The organisation's outposts (OR-1204A-admin-outposts, ADR 0265): places a person enrols, which only dial out
 * to the platform. The platform stores no address and no credential of an outpost's side, so the list shows
 * none: one row per outpost — what it is called, where it stands, its instances, whether one of them is there,
 * its endpoints and connectors — searchable, sortable, in pages; a row opens the outpost's page. The ticked
 * outposts are deleted after a confirmation (the API refuses one that is not revoked or that a connector still
 * routes to, in its own words); creating one opens its own page. People's own runners are listed apart, with no
 * gesture: their owners enrol and approve them.
 */
export function OutpostsList({ org }: { org: string }) {
  const { t } = useMessages();
  const client = useQueryClient();
  const outposts = useQuery({
    queryKey: ["outposts", org],
    queryFn: () => api.outposts(org),
  });
  const all = outposts.data?.items ?? [];
  // A person's own runner is enrolled and approved by its owner, never here: apart, and with no action (S89-54).
  const items = all.filter((outpost) => !outpost.personal);
  const personal = all.filter((outpost) => outpost.personal);
  // What the deployment would refuse, said before anyone tries (S65-24).
  const readiness = deploymentReadiness(outposts.data);
  const columns = useOutpostColumns();
  return (
    <div className="space-y-4">
      <Lead>{t("admin.outposts.lead", { org })}</Lead>
      <Readiness readiness={readiness} />
      {!outposts.data ? (
        <ReadState lecture={outposts} quoi={t("admin.outposts.reading")} />
      ) : (
        <Card title={t("admin.outposts.title")}>
          <div data-testid="outposts">
            <DataTable
              rows={items}
              columns={columns}
              rowKey={(outpost) => outpost.slug}
            rowTestId={(outpost) => `outpost-${outpost.slug}`}
              searchText={(outpost) =>
                [
                  outpost.slug,
                  outpost.display_name,
                  stateLabel(outpost.status),
                  ...outpost.endpoints,
                  ...outpost.connectors,
                ].join(" ")
              }
              searchPlaceholder={t("admin.outposts.search")}
              rowHref={(outpost) => outpostHref(outpost.slug)}
              bulkActions={[
                {
                  key: "delete",
                  label: t("admin.group.delete"),
                  tone: "danger",
                  confirm: (rows) =>
                    rows.length === 1
                      ? t("admin.outpost.deleteQuestion", {
                          slug: rows[0]!.slug,
                        })
                      : t("admin.outposts.deleteManyQuestion", {
                          n: rows.length,
                        }),
                  run: async (rows) => {
                    try {
                      for (const outpost of rows) {
                        try {
                          await api.deleteOutpost(org, outpost.slug);
                        } catch (cause) {
                          // The API's own sentence, with the connectors it names when the outpost is still in use.
                          const said = refusalOf(cause);
                          throw new Error(
                            `${outpost.slug}: ${said.detail}${
                              said.connectors.length > 0
                                ? ` (${said.connectors.join(", ")})`
                                : ""
                            }`,
                          );
                        }
                      }
                    } finally {
                      await client.invalidateQueries({
                        queryKey: ["outposts", org],
                      });
                    }
                  },
                },
              ]}
              // A deployment with outposts switched off creates none: no Create to press (S65-24).
              createHref={readiness.create ? undefined : NEW_OUTPOST_HREF}
              createLabel={t("admin.outposts.newTitle")}
              empty={
                <>
                  <span className="block font-medium">
                    {t("admin.outposts.emptyTitle")}
                  </span>
                  {t("admin.outposts.empty")}
                </>
              }
              caption={t("admin.outposts.title")}
              initialSort={{ key: "outpost", direction: "asc" }}
            />
          </div>
        </Card>
      )}
      {personal.length > 0 && (
        <Card title={t("admin.outposts.personalTitle")} data-testid="personal-runners">
          <p className="pb-2 text-sm text-ink-muted">{t("admin.outposts.personalNote")}</p>
          <DataTable
            rows={personal}
            columns={columns.filter(
              (column) => column.key !== "endpoints" && column.key !== "connectors",
            )}
            rowKey={(outpost) => outpost.slug}
            rowTestId={(outpost) => `outpost-${outpost.slug}`}
            searchText={(outpost) => `${outpost.slug} ${outpost.display_name}`}
            rowHref={(outpost) => outpostHref(outpost.slug)}
            caption={t("admin.outposts.personalTitle")}
          />
        </Card>
      )}
    </div>
  );
}

/** What the deployment would refuse, said before anyone tries (S65-24). */
function Readiness({
  readiness,
}: {
  readiness: ReturnType<typeof deploymentReadiness>;
}) {
  const { t } = useMessages();
  const unready = readiness.create ?? readiness.enrol;
  if (!unready) return null;
  return (
    <div data-testid="outposts-deployment-readiness">
      <Alert
        tone="warn"
        title={
          readiness.create
            ? t("admin.outposts.switchedOff")
            : t("admin.enrol.unavailable")
        }
      >
        {unready}
      </Alert>
    </div>
  );
}

function useOutpostColumns(): DataColumn<Outpost>[] {
  const { t } = useMessages();
  return [
    {
      key: "outpost",
      header: t("admin.refusal.outpost"),
      cell: (outpost) => (
        <span>
          <span data-verbatim>{outpost.display_name}</span>
          {outpost.display_name !== outpost.slug && (
            <span
              className="block font-mono text-xs font-normal text-ink-muted"
              data-verbatim
            >
              {outpost.slug}
            </span>
          )}
        </span>
      ),
      sortValue: (outpost) => outpost.display_name,
    },
    {
      key: "status",
      header: t("admin.outposts.status"),
      cell: (outpost) => (
        <Badge tone={OUTPOST_TONE[outpost.status]}>
          {stateLabel(outpost.status)}
        </Badge>
      ),
      sortValue: (outpost) => stateLabel(outpost.status),
    },
    {
      key: "instances",
      header: t("admin.outposts.instances"),
      cell: (outpost) => <Instances outpost={outpost} />,
      sortValue: (outpost) => outpost.instances.active,
    },
    {
      key: "presence",
      header: t("admin.outposts.presence"),
      cell: (outpost) => {
        const seen = presence(outpost);
        return (
          <Badge tone={seen.online ? "ok" : "neutral"} variant="plain">
            {seen.label}
          </Badge>
        );
      },
      sortValue: (outpost) => outpost.last_seen_at,
    },
    {
      key: "endpoints",
      header: t("admin.outposts.endpoints"),
      cell: (outpost) => (
        <span className="text-xs" data-verbatim>
          {outpost.endpoints.join(", ") || "—"}
        </span>
      ),
      sortValue: (outpost) => outpost.endpoints.length,
    },
    {
      key: "connectors",
      header: t("admin.outposts.connectors"),
      cell: (outpost) => (
        <span className="text-xs" data-verbatim>
          {outpost.connectors.join(", ") || "—"}
        </span>
      ),
      sortValue: (outpost) => outpost.connectors.length,
    },
  ];
}

function Instances({ outpost }: { outpost: Outpost }) {
  const { t } = useMessages();
  const { pending, active, revoked } = outpost.instances;
  return (
    <span className="flex flex-wrap items-center gap-x-2 gap-y-1">
      <span>
        {t(
          active === 1
            ? "admin.outposts.approvedOne"
            : "admin.outposts.approvedMany",
          { count: active },
        )}
      </span>
      {pending > 0 ? (
        <Badge tone="warn">
          {t("admin.outposts.pending", { count: pending })}
        </Badge>
      ) : (
        <span className="text-ink-muted">
          {t("admin.outposts.pending", { count: 0 })}
        </span>
      )}
      <span className="text-ink-muted">
        {t(
          revoked === 1
            ? "admin.outposts.revokedOne"
            : "admin.outposts.revokedMany",
          { count: revoked },
        )}
      </span>
    </span>
  );
}

/**
 * Create an outpost (ADR 0265 §4): the creation page of the outposts' list, which says first what the
 * deployment would refuse. `new` is refused as a slug: it is this page's address.
 */
export function NewOutpostPage({ org }: { org: string }) {
  const { t } = useMessages();
  const outposts = useQuery({
    queryKey: ["outposts", org],
    queryFn: () => api.outposts(org),
  });
  const readiness = deploymentReadiness(outposts.data);
  return (
    <div className="space-y-4">
      <Readiness readiness={readiness} />
      <NewOutpost org={org} switchedOff={readiness.create !== null} />
      <p className="text-sm">
        <Link href="/admin/outposts">{t("admin.outposts.back")}</Link>
      </p>
    </div>
  );
}

/** A new outpost has no instance: its page is where the first one is enrolled, so the creation leads there. */
function NewOutpost({
  org,
  switchedOff,
}: {
  org: string;
  switchedOff: boolean;
}) {
  const client = useQueryClient();
  const router = useRouter();
  const { t } = useMessages();
  const [slug, setSlug] = useState("");
  const [name, setName] = useState("");
  const [busy, setBusy] = useState(false);
  const [refusal, setRefusal] = useState<OutpostRefusal | null>(null);
  const reserved = slug === "new";
  const valid = SLUG.test(slug) && !reserved;
  const wrong = slug !== "" && !valid;

  async function create() {
    setBusy(true);
    setRefusal(null);
    try {
      const created = await api.createOutpost(org, {
        slug,
        ...(name.trim() ? { display_name: name.trim() } : {}),
      });
      await client.invalidateQueries({ queryKey: ["outposts", org] });
      router.push(`/admin/outposts/${created.slug}`);
    } catch (cause) {
      setRefusal(refusalOf(cause));
      setBusy(false);
    }
  }

  return (
    <Card title={t("admin.outposts.newTitle")}>
      <form
        className="space-y-3"
        onSubmit={(event) => {
          event.preventDefault();
          if (valid && !busy) void create();
        }}
      >
        <div className="grid gap-3 sm:grid-cols-2 [&>*]:min-w-0">
          <Field
            label={t("admin.groups.slug")}
            hint={t("admin.outposts.slugHint")}
            error={
              reserved
                ? t("admin.groups.slugReserved")
                : wrong
                  ? t("admin.outposts.slugError")
                  : null
            }
          >
            {(props) => (
              <Input
                {...props}
                value={slug}
                onChange={(event) => setSlug(event.target.value)}
                autoComplete="off"
                placeholder="factory-floor"
              />
            )}
          </Field>
          <Field
            label={t("admin.groups.name")}
            hint={t("admin.groups.nameHint")}
          >
            {(props) => (
              <Input
                {...props}
                value={name}
                onChange={(event) => setName(event.target.value)}
                autoComplete="off"
                maxLength={200}
              />
            )}
          </Field>
        </div>
        <Button
          tone="primary"
          type="submit"
          disabled={!valid || busy || switchedOff}
        >
          {t("admin.outposts.create")}
        </Button>
        {refusal && <RefusalNote refusal={refusal} />}
      </form>
    </Card>
  );
}
