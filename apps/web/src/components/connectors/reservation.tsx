// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery } from "@tanstack/react-query";
import { rich } from "@/components/assistants/rich";
import { ProjectPicker } from "@/components/pickers/directory";
import { ErrorNote, Input } from "@/components/ui";
import { useAllProjects } from "@/lib/all-projects";
import { api } from "@/lib/api";
import { useMessages } from "@/lib/i18n";
import { INSTANCE_NAME } from "@/lib/plugins";

/** Who a new connector instance is kept for (ADR 0393): no project, or one, under the name it answers to. */
export interface Reservation {
  project: string;
  servesAs: string;
}

export const NO_RESERVATION: Reservation = { project: "", servesAs: "" };

export function reservationValid({ servesAs }: Reservation): boolean {
  return servesAs === "" || INSTANCE_NAME.test(servesAs);
}

/** What the creation of an instance carries; nothing when it is reserved to no project. */
export function reservationBody({ project, servesAs }: Reservation) {
  if (!project) return {};
  return {
    exclusive_project: project,
    ...(servesAs ? { serves_as: servesAs } : {}),
  };
}

export function ReservationFields({
  org,
  value,
  onChange,
}: {
  org: string;
  value: Reservation;
  onChange: (value: Reservation) => void;
}) {
  const { t } = useMessages();
  // The picker speaks in slugs; a reservation is kept by the project's id.
  const projects = useAllProjects(org);
  return (
    <div className="space-y-1">
      <label className="block space-y-1">
        <span className="text-xs text-ink-muted">
          {t("admin.connectors.reserveTo")}
        </span>
        <ProjectPicker
          org={org}
          aria-label={t("admin.connectors.reserveTo")}
          emptyLabel={t("admin.connectors.reserveToNone")}
          value={
            projects.data?.find((p) => p.id === value.project)?.slug ?? ""
          }
          onChange={(slug) => {
            const chosen = projects.data?.find((p) => p.slug === slug);
            onChange(
              chosen ? { ...value, project: chosen.id } : NO_RESERVATION,
            );
          }}
        />
      </label>
      {projects.error && <ErrorNote>{projects.error.message}</ErrorNote>}
      {value.project && (
        <label className="block space-y-1">
          <span className="text-xs text-ink-muted">
            {t("admin.connectors.servesAs")}
          </span>
          <Input
            value={value.servesAs}
            onChange={(event) =>
              onChange({ ...value, servesAs: event.target.value })
            }
          />
        </label>
      )}
      <p className="text-xs text-ink-muted">
        {t("admin.connectors.reserveHint")}
        {!reservationValid(value) && t("assistants.plugins.invalid")}
      </p>
    </div>
  );
}

/** What a reserved connector says in place of its availability, which nothing changes. */
export function ReservedNote({
  project,
  servesAs,
}: {
  project: string;
  servesAs: string | null | undefined;
}) {
  const { t } = useMessages();
  return (
    <p className="mb-3 text-sm" data-testid="reserved-to">
      {rich(
        t(
          servesAs
            ? "admin.connectors.reservedAs"
            : "admin.connectors.reservedTo",
        ),
        {
          project: <strong data-verbatim>{project}</strong>,
          name: <code data-verbatim>{servesAs}</code>,
        },
      )}
    </p>
  );
}

/** What deleting a reserved instance does to its project (ADR 0393): said before the deletion. */
export function ReservedRemoval({ org, name }: { org: string; name: string }) {
  const { t } = useMessages();
  const found = useQuery({
    queryKey: ["reserved-removal", org, name],
    queryFn: () => api.orgConnector(org, name),
  });
  const project = found.data?.exclusive_project;
  if (!project) return null;
  return (
    <p data-testid="reserved-removal">
      {rich(t("admin.connectors.reservedRemoval"), {
        project: <strong data-verbatim>{project}</strong>,
        name: <code data-verbatim>{found.data?.serves_as || name}</code>,
      })}
    </p>
  );
}
