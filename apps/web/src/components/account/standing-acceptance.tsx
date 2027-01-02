// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useMemo, useState } from "react";
import { ConfirmedGesture } from "@/components/confirmed-gesture";
import { ProjectPicker } from "@/components/pickers/directory";
import {
  Badge,
  Button,
  Card,
  ErrorNote,
  Field,
  Input,
  Select,
} from "@/components/ui";
import { api } from "@/lib/api";
import { shortDate } from "@/lib/format";
import { useMessages } from "@/lib/i18n";
import type { StandingAcceptance, StandingAcceptanceList } from "@/lib/types";

const OPENERS = ["mine", "maintainers", "members"] as const;
type Openers = (typeof OPENERS)[number];
const WIDTH = ["none", ...OPENERS];
const MAX_OPEN = 50;
const MAX_DAYS = 90;

const key = (org: string | null | undefined) => ["standing-acceptances", org];

export function useMyStandingAcceptances(org: string | null | undefined) {
  return useQuery({
    queryKey: key(org),
    queryFn: () => api.myStandingAcceptances(org!),
    enabled: Boolean(org),
    retry: false,
  });
}

/** Only a maintainer of a project has one to give; one already given stays shown to be ended. */
export function shown(list: StandingAcceptanceList | undefined): boolean {
  return Boolean(list && (list.projects.length > 0 || list.items.length > 0));
}

const whole = (text: string, ceiling: number) => {
  const value = Number(text.trim());
  return Number.isInteger(value) && value >= 1 && value <= ceiling ? value : null;
};

/**
 * Accept in advance the work items offered to me (ADR 0404): what I agreed to, until when, and a way to end it at
 * once. The gesture is mine alone, from a session signed in less than ten minutes ago: the API refuses it
 * otherwise, and the provider is asked again.
 */
export function StandingAcceptanceCard({
  org,
  id,
  className,
}: {
  org: string | null | undefined;
  id?: string;
  className?: string;
}) {
  const { t } = useMessages();
  const client = useQueryClient();
  const list = useMyStandingAcceptances(org);
  const [project, setProject] = useState("");
  const [openers, setOpeners] = useState<Openers>("maintainers");
  const [max, setMax] = useState("10");
  const [days, setDays] = useState(String(MAX_DAYS));
  const [busy, setBusy] = useState(false);
  const [given, setGiven] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const maintained = useMemo(
    () => (list.data?.projects ?? []).map((each) => each.slug),
    [list.data],
  );
  if (!org || !list.data || !shown(list.data)) return null;
  const { items, projects, open_items: open } = list.data;
  const maxOpen = whole(max, MAX_OPEN);
  const lasts = whole(days, MAX_DAYS);
  // What the project's own settings admit wins over what is chosen here: said before the gesture.
  const narrowed = projects.filter(
    (p) =>
      (!project || p.slug === project) &&
      WIDTH.indexOf(p.admits) < WIDTH.indexOf(openers),
  );
  const reread = () => client.invalidateQueries({ queryKey: key(org) });

  async function give() {
    if (!org || maxOpen === null || lasts === null) return;
    setBusy(true);
    setError(null);
    setGiven(false);
    try {
      await api.giveMyStandingAcceptance(org, {
        ...(project ? { project } : {}),
        openers,
        max_open: maxOpen,
        days: lasts,
      });
      setGiven(true);
      await reread();
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : String(cause));
    } finally {
      setBusy(false);
    }
  }

  const place = (slug: string | null) =>
    slug === null
      ? t("shell.standingAcceptance.everywhere")
      : (projects.find((p) => p.slug === slug)?.name ?? slug);
  const state = (each: StandingAcceptance) =>
    each.ended === "expired"
      ? t("shell.standingAcceptance.expired", { when: shortDate(each.expires_at) })
      : each.ended
        ? t("shell.standingAcceptance.notMaintainer")
        : t("shell.standingAcceptance.until", { when: shortDate(each.expires_at) });

  return (
    <Card
      title={t("shell.standingAcceptance.title")}
      info={t("shell.standingAcceptance.info")}
      id={id}
      className={className}
    >
      <div className="space-y-3" data-testid="standing-acceptance">
        <p className="text-sm text-ink-muted">{t("shell.standingAcceptance.lead")}</p>
        {items.length > 0 && (
          <ul className="space-y-2">
            {items.map((each) => (
              <li key={each.id} className="flex flex-wrap items-center gap-2 text-sm">
                <span className="font-medium text-ink" data-verbatim>
                  {place(each.project)}
                </span>
                <span className="text-ink-muted">
                  {t("shell.standingAcceptance.whose")}{" "}
                  {t(`shell.standingAcceptance.${each.openers}`)} ·{" "}
                  {t("shell.standingAcceptance.upTo", { max: each.max_open })}
                </span>
                <Badge tone={each.ended ? "warn" : "ok"}>{state(each)}</Badge>
                <ConfirmedGesture
                  question={t("shell.standingAcceptance.endQuestion")}
                  confirmer={t("shell.standingAcceptance.endConfirm")}
                  action={() => api.revokeMyStandingAcceptance(org, each.id)}
                  onDone={() => void reread()}
                >
                  {t("shell.standingAcceptance.end")}
                </ConfirmedGesture>
              </li>
            ))}
          </ul>
        )}
        {open > 0 && (
          <p className="text-sm text-ink-muted">
            {t("shell.standingAcceptance.open", { count: open })}
          </p>
        )}
        {projects.length > 0 && (
          <form
            className="space-y-3 border-t border-line pt-3"
            onSubmit={(event) => {
              event.preventDefault();
              void give();
            }}
          >
            <div className="grid gap-3 sm:grid-cols-2">
              <Field label={t("shell.standingAcceptance.where")}>
                {(p) => (
                  <ProjectPicker
                    {...p}
                    org={org}
                    only={maintained}
                    value={project}
                    onChange={setProject}
                    emptyLabel={t("shell.standingAcceptance.everywhere")}
                  />
                )}
              </Field>
              <Field label={t("shell.standingAcceptance.whose")}>
                {(p) => (
                  <Select
                    {...p}
                    value={openers}
                    onChange={(e) => setOpeners(e.target.value as Openers)}
                  >
                    {OPENERS.map((each) => (
                      <option key={each} value={each}>
                        {t(`shell.standingAcceptance.${each}`)}
                      </option>
                    ))}
                  </Select>
                )}
              </Field>
              <Field
                label={t("shell.standingAcceptance.max")}
                hint={t("shell.standingAcceptance.maxHint")}
                error={
                  maxOpen === null
                    ? t("shell.standingAcceptance.wrong", { ceiling: MAX_OPEN })
                    : undefined
                }
              >
                {(p) => (
                  <Input
                    {...p}
                    inputMode="numeric"
                    value={max}
                    onChange={(e) => setMax(e.target.value)}
                  />
                )}
              </Field>
              <Field
                label={t("shell.standingAcceptance.days")}
                hint={t("shell.standingAcceptance.daysHint")}
                error={
                  lasts === null
                    ? t("shell.standingAcceptance.wrong", { ceiling: MAX_DAYS })
                    : undefined
                }
              >
                {(p) => (
                  <Input
                    {...p}
                    inputMode="numeric"
                    value={days}
                    onChange={(e) => setDays(e.target.value)}
                  />
                )}
              </Field>
            </div>
            {narrowed.map((each) => (
              <p key={each.slug} className="text-sm text-warn">
                {t("shell.standingAcceptance.narrowed", {
                  project: each.name,
                  admits: t(`shell.standingAcceptance.admits.${each.admits}`),
                })}
              </p>
            ))}
            <p className="text-sm text-ink-muted">{t("shell.standingAcceptance.lends")}</p>
            <div className="flex flex-wrap items-center justify-end gap-3">
              {given && (
                <p className="text-sm text-ok" role="status">
                  {t("shell.standingAcceptance.given")}
                </p>
              )}
              {error && <ErrorNote>{error}</ErrorNote>}
              <Button
                tone="primary"
                type="submit"
                disabled={busy || maxOpen === null || lasts === null}
              >
                {t("shell.standingAcceptance.give")}
              </Button>
            </div>
          </form>
        )}
      </div>
    </Card>
  );
}
