// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import {
  Alert,
  Badge,
  Button,
  Card,
  Empty,
  Field,
  Input,
  Lead,
  ReadState,
  Table,
  TBody,
  TD,
  TH,
  THead,
  TR,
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

/**
 * The organisation's outposts: places a person enrols, which only dial out to the platform. The
 * platform stores no address and no credential of an outpost's side, so the list shows none: what an
 * outpost is called, where it stands, how many instances it has, and whether one of them is there.
 */
export function OutpostsList({ org }: { org: string }) {
  const { t } = useMessages();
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
  const unready = readiness.create ?? readiness.enrol;
  return (
    <div className="space-y-4">
      <Lead>{t("admin.outposts.lead", { org })}</Lead>
      <ReadState lecture={outposts} quoi={t("admin.outposts.reading")} />
      {unready && (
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
      )}
      {outposts.data && all.length === 0 && (
        <Empty title={t("admin.outposts.emptyTitle")}>
          {t("admin.outposts.empty")}
        </Empty>
      )}
      {items.length > 0 && (
        <Card title={t("admin.outposts.title")} padding="sm">
          <Table data-testid="outposts">
            <THead>
              <TR>
                <TH>{t("admin.refusal.outpost")}</TH>
                <TH>{t("admin.outposts.status")}</TH>
                <TH>{t("admin.outposts.instances")}</TH>
                <TH>{t("admin.outposts.presence")}</TH>
                <TH>{t("admin.outposts.endpoints")}</TH>
                <TH>{t("admin.outposts.connectors")}</TH>
              </TR>
            </THead>
            <TBody>
              {items.map((outpost) => (
                <OutpostRow key={outpost.slug} outpost={outpost} />
              ))}
            </TBody>
          </Table>
        </Card>
      )}
      {personal.length > 0 && (
        <Card title={t("admin.outposts.personalTitle")} padding="sm" data-testid="personal-runners">
          <p className="px-3 pb-2 text-sm text-ink-muted">{t("admin.outposts.personalNote")}</p>
          <Table>
            <THead>
              <TR>
                <TH>{t("admin.refusal.outpost")}</TH>
                <TH>{t("admin.outposts.status")}</TH>
                <TH>{t("admin.outposts.instances")}</TH>
                <TH>{t("admin.outposts.presence")}</TH>
              </TR>
            </THead>
            <TBody>
              {personal.map((outpost) => (
                <OutpostRow key={outpost.slug} outpost={outpost} personal />
              ))}
            </TBody>
          </Table>
        </Card>
      )}
      <NewOutpost org={org} switchedOff={readiness.create !== null} />
    </div>
  );
}

function OutpostRow({ outpost, personal = false }: { outpost: Outpost; personal?: boolean }) {
  const { t } = useMessages();
  const seen = presence(outpost);
  const { pending, active, revoked } = outpost.instances;
  return (
    <TR data-testid={`outpost-${outpost.slug}`}>
      <TD>
        <Link
          href={`/admin/outposts/${outpost.slug}`}
          className="font-medium"
          data-verbatim
        >
          {outpost.display_name}
        </Link>
        {outpost.display_name !== outpost.slug && (
          <span
            className="block font-mono text-xs text-ink-muted"
            data-verbatim
          >
            {outpost.slug}
          </span>
        )}
      </TD>
      <TD>
        <Badge tone={OUTPOST_TONE[outpost.status]}>
          {stateLabel(outpost.status)}
        </Badge>
      </TD>
      <TD>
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
      </TD>
      <TD>
        <Badge tone={seen.online ? "ok" : "neutral"} variant="plain">
          {seen.label}
        </Badge>
      </TD>
      {!personal && (
        <TD className="text-xs" data-verbatim>
          {outpost.endpoints.join(", ") || "—"}
        </TD>
      )}
      {!personal && (
        <TD className="text-xs" data-verbatim>
          {outpost.connectors.join(", ") || "—"}
        </TD>
      )}
    </TR>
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
  const wrong = slug !== "" && !SLUG.test(slug);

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
          if (SLUG.test(slug) && !busy) void create();
        }}
      >
        <div className="grid gap-3 sm:grid-cols-2 [&>*]:min-w-0">
          <Field
            label={t("admin.groups.slug")}
            hint={t("admin.outposts.slugHint")}
            error={wrong ? t("admin.outposts.slugError") : null}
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
          disabled={!SLUG.test(slug) || busy || switchedOff}
        >
          {t("admin.outposts.create")}
        </Button>
        {refusal && <RefusalNote refusal={refusal} />}
      </form>
    </Card>
  );
}
