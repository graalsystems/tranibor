// SPDX-License-Identifier: Apache-2.0
"use client";

/**
 * Every customer of an app with its version (S112-44): a `dry_run` for all says what would change and what
 * blocks it; one customer moves from its row in every edition; several at once are the edition's `app_fleet`.
 */
import { useState } from "react";
import type { AppInstallation, AppRollout, AppRolloutStart, AppRolloutStep } from "@tranibor/contracts/api";
import { ConfirmedGesture } from "@/components/confirmed-gesture";
import { DataTable, type DataColumn, type ServerMore } from "@/components/data-table";
import { Button, Card, ErrorNote, Select } from "@/components/ui";
import { useMessages } from "@/lib/i18n";
import { customerHref, said, StatusBadge } from "../common";
import { byAttention, STACKED, StepState, Why } from "./reasons";

interface Row {
  slug: string;
  name: string;
  version: string;
  status?: AppInstallation["status"];
  /** What the `dry_run` says, or else what the last update said of them. */
  step?: AppRolloutStep;
}

export function Customers({
  app,
  installed,
  versions,
  rows,
  more,
  last,
  open,
  fleet,
  onStart,
}: {
  app: string;
  /** The plugin's version the organisation has: where an update goes unless another is chosen. */
  installed: string;
  versions: string[];
  rows: AppInstallation[];
  more: ServerMore;
  /** By customer, the step of the latest update that moved or refused them. */
  last: Map<string, AppRolloutStep>;
  /** An update is under way or waiting: the server takes no second one. */
  open: boolean;
  fleet: boolean | undefined;
  onStart: (body: AppRolloutStart) => Promise<AppRollout>;
}) {
  const { t } = useMessages();
  const [picked, setPicked] = useState("");
  const version = picked || installed;
  const [check, setCheck] = useState<AppRollout | null>(null);
  const [checking, setChecking] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [first, setFirst] = useState<string[]>([]);
  const forget = () => {
    setCheck(null);
    setFirst([]);
  };

  async function see() {
    setChecking(true);
    setError(null);
    try {
      setCheck(await onStart({ app, version, dry_run: true }));
      setFirst([]);
    } catch (cause) {
      setError(said(cause, t("appsAdmin.refused")));
    } finally {
      setChecking(false);
    }
  }

  async function move(body: Omit<AppRolloutStart, "app" | "version">) {
    await onStart({ app, version, ...body });
    forget();
  }

  const table: Row[] = check
    ? byAttention(check.steps).map((step) => ({
        slug: step.installation,
        name: step.customer,
        version: step.from_version,
        status: rows.find((r) => r.slug === step.installation)?.status,
        step,
      }))
    : rows.map((row) => {
        const step = last.get(row.slug);
        return {
          slug: row.slug,
          name: row.customer,
          version: row.version,
          status: row.status,
          // Why they are not there: an old failure of a customer since moved is not said.
          step: step && step.status !== "done" && row.version !== version ? step : undefined,
        };
      });
  const movable = check ? check.counts.planned : 0;
  const choose = Boolean(check && fleet && !open && movable > 1);

  const columns: DataColumn<Row>[] = [
    {
      key: "customer",
      header: t("appsRollouts.col.customer"),
      cell: (row) => (
        <>
          <span className="font-medium" data-verbatim>
            {row.name}
          </span>{" "}
          {row.status && row.status !== "ready" && <StatusBadge status={row.status} />}
        </>
      ),
    },
    { key: "version", header: t("appsRollouts.col.version"), cell: (row) => (
        <>
          <span className="text-ink-muted md:hidden">{t("appsRollouts.col.version")} </span>
          <span data-verbatim>{row.version}</span>
        </>
      ),
    },
    {
      key: "why",
      header: t("appsRollouts.col.why"),
      cell: (row) =>
        row.step ? (
          <div className="space-y-1">
            <StepState step={row.step} check={Boolean(check)} />
            <Why step={row.step} />
          </div>
        ) : row.version === version ? (
          <span className="text-ink-muted">{t("appsRollouts.upToDate")}</span>
        ) : null,
    },
    {
      key: "update",
      header: <span className="sr-only">{t("appsRollouts.update")}</span>,
      cell: (row) =>
        !open &&
        row.version !== version &&
        !(check && (row.step?.status !== "planned" || row.step.blocked_by?.length)) && (
          <ConfirmedGesture
            ton="primary"
            question={t("appsRollouts.updateAsk", { name: row.name, from: row.version, version })}
            confirmer={t("appsRollouts.update")}
            action={() => move({ installations: [row.slug] })}
          >
            {t("appsRollouts.update")}
          </ConfirmedGesture>
        ),
    },
  ];
  if (choose)
    columns.splice(1, 0, {
      key: "first",
      header: t("appsRollouts.first"),
      cell: (row) =>
        row.step?.status === "planned" && (
          <label className="inline-flex items-center gap-2">
            <input
              type="checkbox"
              className="size-5 accent-[var(--tranibor-accent)]"
              aria-label={t("appsRollouts.goesFirst", { name: row.name })}
              checked={first.includes(row.slug)}
              // The contract takes 50 at most.
              disabled={!first.includes(row.slug) && first.length >= 50}
              onChange={() =>
                setFirst(first.includes(row.slug) ? first.filter((s) => s !== row.slug) : [...first, row.slug])
              }
            />
            <span className="md:hidden">{t("appsRollouts.first")}</span>
          </label>
        ),
    });

  return (
    <Card title={t("appsRollouts.customers")}>
      <div className="space-y-3 text-sm">
        <div className="flex flex-wrap items-end gap-2">
          <label className="space-y-1">
            <span className="block text-xs text-ink-muted">{t("appsRollouts.target")}</span>
            <Select
              className="w-auto"
              value={version}
              onChange={(event) => {
                setPicked(event.target.value);
                forget();
              }}
            >
              {versions.map((each) => (
                <option key={each} value={each}>
                  {each === installed ? t("appsRollouts.targetInstalled", { version: each }) : each}
                </option>
              ))}
            </Select>
          </label>
          <Button disabled={checking || !version} onClick={() => void see()}>
            {checking ? t("appsRollouts.checking") : t("appsRollouts.check")}
          </Button>
        </div>
        {open && <p>{t("appsRollouts.open")}</p>}
        {fleet === false && <p>{t("appsRollouts.oneAtATime")}</p>}
        {error && <ErrorNote>{error}</ErrorNote>}
        {check && (
          <div role="status" data-testid="rollout-check" className="space-y-2">
            <p className="font-medium">
              {t("appsRollouts.checkOne", { version, ok: movable, blocked: check.counts.failed + check.counts.skipped })}
            </p>
            <Button size="sm" onClick={forget}>
              {t("appsRollouts.closeCheck")}
            </Button>
            {fleet && !open && movable === 0 && <p>{t("appsRollouts.nothing")}</p>}
            {choose && <p>{t("appsRollouts.firstHelp")}</p>}
            {fleet && !open && movable > 0 && (
              <ConfirmedGesture
                ton="primary"
                tonDuBouton="primary"
                question={
                  movable === 1
                    ? t("appsRollouts.allAskOne", { version })
                    : t("appsRollouts.allAsk", { n: movable, version })
                }
                confirmer={movable === 1 ? t("appsRollouts.allOne") : t("appsRollouts.all", { n: movable })}
                action={() => move(first.length > 0 ? { first } : {})}
              >
                {movable === 1 ? t("appsRollouts.allOne") : t("appsRollouts.all", { n: movable })}
              </ConfirmedGesture>
            )}
          </div>
        )}
        <div className={STACKED}>
          <DataTable
            // A check holds every customer it names; the list without one is paged by the server.
            key={check ? "check" : "list"}
            caption={t("appsRollouts.customers")}
            testId="rollout-customers"
            rowTestId={() => "rollout-customer"}
            rows={table}
            rowKey={(row) => row.slug}
            rowHref={(row) => customerHref(row.slug)}
            columns={columns}
            more={check ? undefined : more}
          />
        </div>
      </div>
    </Card>
  );
}
