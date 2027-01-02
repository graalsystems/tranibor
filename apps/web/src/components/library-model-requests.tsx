// SPDX-License-Identifier: Apache-2.0
"use client";

/**
 * What a member does about a model that is not theirs yet (S106-44, ADR 0384): the project that sets the
 * context, the state of a model in it, asking for it, taking the request back, and their own requests with
 * the administrator's answer. A refusal of the API is said in words, never as a status code.
 */
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useId, useRef, useState } from "react";
import { DataTable, type DataColumn } from "@/components/data-table";
import { Badge, Button, ErrorNote, Field, Select, Textarea, type Tone } from "@/components/ui";
import { api, ApiError } from "@/lib/api";
import { useLiveProjects } from "@/lib/all-projects";
import { cn } from "@/lib/cn";
import { useDataPolicyMode } from "@/lib/data-policy";
import { shortDate } from "@/lib/format";
import { useMessages, type MessageKey } from "@/lib/i18n";
import { modelHref, stateOf } from "@/lib/library-models";
import { useSession } from "@/lib/session";
import type { ModelAvailability, ModelRequest, UsableModel } from "@/lib/types";

const key = (name: string) => `partsB.libraryModelRequests.${name}` as MessageKey;

export const STATE_LABEL: Record<ModelAvailability, MessageKey> = {
  usable: key("state.usable"),
  on_request: key("state.on_request"),
  refused_by_data: key("state.refused_by_data"),
  unavailable: key("state.unavailable"),
};
const STATE_TONE: Record<ModelAvailability, Tone> = {
  usable: "ok",
  on_request: "waiting",
  refused_by_data: "warn",
  unavailable: "neutral",
};
const REQUEST_TONE: Record<ModelRequest["status"], Tone> = {
  pending: "waiting",
  approved: "ok",
  refused: "danger",
  withdrawn: "neutral",
};

/** The catalogue read of the Library: every model, with its state for the project (ADR 0384). */
export function useLibraryModels(org: string, project: string) {
  return useQuery({
    queryKey: ["usable-models", org, "library", "all", project],
    queryFn: () => api.usableModels(org, { usage: "any", include: "all", ...(project ? { project } : {}) }),
  });
}

function useMyRequests(org: string) {
  return useQuery({ queryKey: ["model-requests", org, "mine"], queryFn: () => api.myModelRequests(org) });
}

/** Ask and withdraw change both the states and the requests: read both again. */
function useRefresh(org: string) {
  const client = useQueryClient();
  return () =>
    Promise.all([
      client.invalidateQueries({ queryKey: ["usable-models", org] }),
      client.invalidateQueries({ queryKey: ["model-requests", org] }),
    ]);
}

/** A refusal in words, and the API's own sentence where it says why (never its status or its body). */
function Refusal({ error, asked }: { error: unknown; asked: "create" | "withdraw" }) {
  const { t } = useMessages();
  const status = error instanceof ApiError ? error.status : 0;
  const known =
    status === 429
      ? "error.tooMany"
      : status === 403
        ? "error.forbidden"
        : status === 409
          ? asked === "create"
            ? "error.conflict"
            : "error.notPending"
          : asked === "create"
            ? "error.send"
            : "error.withdraw";
  const detail = error instanceof ApiError && status !== 429 && status !== 403 ? error.problem.detail : undefined;
  return (
    <div role="alert" className="space-y-1 text-sm text-failed-ink">
      <p>{t(key(known))}</p>
      {detail && <p data-verbatim>{detail}</p>}
    </div>
  );
}

export function ProjectPicker({ value, onChange }: { value: string; onChange: (project: string) => void }) {
  const { t } = useMessages();
  const { org } = useSession();
  const projects = useLiveProjects(org);
  return (
    <Select className="w-56 max-w-full" aria-label={t(key("project.context"))} value={value} onChange={(event) => onChange(event.target.value)}>
      <option value="">{t(key("project.none"))}</option>
      {(projects.data ?? []).map((p) => (
        <option key={p.slug} value={p.slug}>
          {p.name}
        </option>
      ))}
    </Select>
  );
}

/** The API's own sentence, where it says more than the state: "on request" already says all of its own. */
const reasonOf = (model: UsableModel) => stateOf(model) !== "on_request" && model.availability_reason;

export function StateCell({ model }: { model: UsableModel }) {
  const { t } = useMessages();
  const state = stateOf(model);
  return (
    <span className="flex flex-col items-start gap-0.5">
      <Badge tone={STATE_TONE[state]}>{t(STATE_LABEL[state])}</Badge>
      {model.granted && <span className="text-ink-muted">{t(key("granted"))}</span>}
      {model.pending_request_id && <span className="text-ink-muted">{t(key("asked"))}</span>}
      {reasonOf(model) && (
        <span className="max-w-xs text-ink-muted" data-verbatim>
          {model.availability_reason}
        </span>
      )}
    </span>
  );
}

function Withdraw({ id }: { id: string }) {
  const { t } = useMessages();
  const { org } = useSession();
  const refresh = useRefresh(org);
  const withdraw = useMutation({ mutationFn: () => api.withdrawModelRequest(org, id), onSettled: refresh });
  return (
    <span className="flex flex-col items-start gap-1">
      <Button size="sm" onClick={() => withdraw.mutate()} disabled={withdraw.isPending}>
        {t(key("withdraw"))}
      </Button>
      {withdraw.error && <Refusal error={withdraw.error} asked="withdraw" />}
    </span>
  );
}

/** The band of one model's page: its state for the project, the request that waits, or the button to ask. */
export function StateBand({ model, project }: { model: UsableModel; project: string }) {
  const { t } = useMessages();
  const { org } = useSession();
  const mine = useMyRequests(org);
  // The API keeps the data warning whatever the mode, for the administrator. A policy that is `off` restricts
  // nothing, and this page says so: the member reads no warning under it (S106-26).
  const warned = useDataPolicyMode(org) !== "off";
  const [asking, setAsking] = useState(false);
  const state = stateOf(model);
  const pending = (mine.data ?? []).filter(
    (r) => r.status === "pending" && r.model_name === model.model_name && (!project || r.project === project),
  );
  // Someone else of the project asked first: the request waits, and it is not this person's to take back.
  // Not said before the person's own requests are read: theirs would pass for another's for an instant.
  const others = !!model.pending_request_id && !!mine.data && !pending.some((r) => r.id === model.pending_request_id);
  // Without a project, a request waiting in one does not stop asking for another.
  const waiting = !!model.pending_request_id || (!!project && pending.length > 0);
  const usable = state === "usable";
  // Without a project the API says no model is requestable: the dialog asks for the project.
  const askable = model.requestable || (state === "on_request" && !project);
  // The last request decides what is said (one waits at most, so it is also the last decided): a refusal answered
  // by a later request, approved, withdrawn or waiting, says nothing any more.
  const last = (mine.data ?? [])
    .filter((r) => r.project === project && r.model_name === model.model_name)
    .sort((a, b) => b.created_at.localeCompare(a.created_at))[0];
  return (
    <section
      className={cn(
        "space-y-2 rounded-md border p-4",
        usable ? "border-succeeded-line bg-succeeded-soft" : "border-waiting-line bg-waiting-soft",
      )}
      data-testid="state-band"
    >
      <p className="font-medium">{t(key(`band.${state}`))}</p>
      {model.granted && <p className="text-sm">{t(key("band.granted"))}</p>}
      {!usable && reasonOf(model) && (
        <p className="text-sm" data-verbatim data-testid="state-reason">
          {model.availability_reason}
        </p>
      )}
      {pending.map((r) => (
        <div key={r.id} className="space-y-1 text-sm" data-testid="pending-request">
          <p>
            {t(key("pending.yours"))} <span data-verbatim>{r.project}</span>
          </p>
          <p className="text-ink-muted" data-verbatim>
            {r.reason}
          </p>
          {warned && r.data_warning && <p data-verbatim>{r.data_warning}</p>}
          <Withdraw id={r.id} />
        </div>
      ))}
      {others && <p className="text-sm">{t(key("pending.others"))}</p>}
      {!usable && last?.status === "refused" && (
        <div className="space-y-1 text-sm" data-testid="refused-request">
          <p>{t(key("refused.on"), { date: shortDate(last.decided_at) })}</p>
          {last.decision_reason && (
            <p className="break-words" data-verbatim>
              {last.decision_reason}
            </p>
          )}
        </div>
      )}
      {!waiting && !usable && askable && (
        <Button tone="primary" onClick={() => setAsking(true)}>
          {t(key("ask"))}
        </Button>
      )}
      {!usable && !askable && <p className="text-sm">{t(key("notRequestable"))}</p>}
      {asking && <AskDialog model={model} project={project} onClose={() => setAsking(false)} />}
    </section>
  );
}

/** "Ask for this model": the project and the reason, both required. */
function AskDialog({ model, project, onClose }: { model: UsableModel; project: string; onClose: () => void }) {
  const { t } = useMessages();
  const { org } = useSession();
  const ref = useRef<HTMLDialogElement>(null);
  const titleId = useId();
  const refresh = useRefresh(org);
  const projects = useLiveProjects(org);
  const [chosen, setChosen] = useState(project);
  const [reason, setReason] = useState("");
  // A usable model names no catalogue entry, and a request is made for an entry: the catalogue gives it.
  const catalogue = useQuery({ queryKey: ["model-catalogue", org], queryFn: () => api.modelCatalogue(org) });
  const entry = catalogue.data?.entries.find((e) => e.model_name === model.model_name);
  const send = useMutation({
    mutationFn: (entryId: string) =>
      api.createModelRequest(org, { entry_id: entryId, project: chosen, reason: reason.trim() }),
    onSuccess: async () => {
      await refresh();
      onClose();
    },
  });
  useEffect(() => {
    const dialog = ref.current;
    if (!dialog || dialog.open) return;
    // jsdom has no `showModal`: the attribute is enough to show it there.
    if (typeof dialog.showModal === "function") dialog.showModal();
    else dialog.setAttribute("open", "");
  }, []);
  const missing = catalogue.data !== undefined && !entry;
  return (
    <dialog
      ref={ref}
      aria-labelledby={titleId}
      onCancel={onClose}
      className="raised m-auto w-[min(30rem,calc(100vw-2rem))] rounded-md border border-line p-0 text-ink shadow-lg backdrop:bg-black/40"
    >
      <form
        className="space-y-3 p-5"
        onSubmit={(event) => {
          event.preventDefault();
          if (entry) send.mutate(entry.id);
        }}
      >
        <h2 id={titleId} className="text-[15px] font-semibold">
          {t(key("ask"))}
        </h2>
        <p className="text-sm text-ink-muted" data-verbatim>
          {model.display_name}
        </p>
        <Field label={t(key("dialog.project"))}>
          {(field) => (
            <Select {...field} required className="w-full" value={chosen} onChange={(e) => setChosen(e.target.value)}>
              <option value="">{t(key("dialog.choose"))}</option>
              {(projects.data ?? []).map((p) => (
                <option key={p.slug} value={p.slug}>
                  {p.name}
                </option>
              ))}
            </Select>
          )}
        </Field>
        <Field label={t(key("dialog.reason"))} hint={t(key("dialog.reasonHint"))}>
          {(field) => (
            <Textarea
              {...field}
              required
              maxLength={500}
              className="w-full"
              value={reason}
              onChange={(e) => setReason(e.target.value)}
            />
          )}
        </Field>
        {(catalogue.error || missing) && <ErrorNote>{t(key("error.send"))}</ErrorNote>}
        {send.error && <Refusal error={send.error} asked="create" />}
        <div className="flex justify-end gap-2">
          <Button onClick={onClose}>{t(key("dialog.cancel"))}</Button>
          <Button type="submit" tone="primary" disabled={!entry || !chosen || !reason.trim() || send.isPending}>
            {t(key("dialog.send"))}
          </Button>
        </div>
      </form>
    </dialog>
  );
}

/** The person's own requests, newest first, with the answer to each. */
export function MyRequests() {
  const { t } = useMessages();
  const { org } = useSession();
  const mine = useMyRequests(org);
  const columns: DataColumn<ModelRequest>[] = [
    {
      key: "model",
      header: t("partsB.libraryModels.col.model"),
      cell: (r) => <span data-verbatim>{r.display_name}</span>,
      sortValue: (r) => r.display_name,
    },
    {
      key: "project",
      header: t(key("col.project")),
      cell: (r) => <span data-verbatim>{r.project}</span>,
      sortValue: (r) => r.project,
    },
    {
      key: "asked",
      header: t(key("col.asked")),
      className: "text-xs",
      cell: (r) => (
        <span className="flex flex-col">
          <span data-verbatim>{shortDate(r.created_at)}</span>
          <span className="max-w-xs text-ink-muted" data-verbatim>
            {r.reason}
          </span>
        </span>
      ),
      sortValue: (r) => r.created_at,
    },
    {
      key: "status",
      header: t(key("col.status")),
      cell: (r) => (
        <span className="flex flex-col items-start gap-0.5">
          <Badge tone={REQUEST_TONE[r.status]}>{t(key(`status.${r.status}`))}</Badge>
          {r.status === "approved" && r.decision_scope && (
            <span className="text-xs text-ink-muted">{t(key(`scope.${r.decision_scope}`))}</span>
          )}
        </span>
      ),
      sortValue: (r) => r.status,
    },
    {
      key: "answer",
      header: t(key("col.answer")),
      className: "text-xs",
      cell: (r) =>
        r.decision_reason ? (
          <span className="max-w-xs" data-verbatim>
            {r.decision_reason}
          </span>
        ) : r.status === "pending" ? (
          <Withdraw id={r.id} />
        ) : null,
    },
  ];
  return (
    <section className="space-y-3" aria-labelledby="my-model-requests" data-testid="my-requests">
      <h2 id="my-model-requests" className="text-[15px] font-semibold">
        {t(key("mine.title"))}
      </h2>
      {mine.error ? (
        <ErrorNote>{t(key("mine.error"))}</ErrorNote>
      ) : !mine.data ? (
        <p className="text-sm text-ink-muted">{t(key("mine.reading"))}</p>
      ) : mine.data.length === 0 ? (
        <p className="text-sm text-ink-muted">{t(key("mine.empty"))}</p>
      ) : (
        <DataTable
          rows={mine.data}
          columns={columns}
          rowKey={(r) => r.id}
          searchText={(r) => [r.display_name, r.model_name, r.project, r.reason].join(" ")}
          searchPlaceholder={t(key("mine.search"))}
          rowHref={(r) => modelHref(r.model_name, r.project)}
          caption={t(key("mine.title"))}
          testId="model-requests"
          rowTestId={(r) => `request-${r.id}`}
        />
      )}
    </section>
  );
}
