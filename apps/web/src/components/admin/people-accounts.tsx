// SPDX-License-Identifier: Apache-2.0
"use client";

import { useMutation, useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Alert, Button, Card, Field, Input } from "@/components/ui";
import { ApiError, api } from "@/lib/api";
import { useMessages } from "@/lib/i18n";
import type { PlatformUser, UserMergeReport } from "@/lib/types";

const total = (counts: Record<string, number>) =>
  Object.values(counts).reduce((sum, n) => sum + n, 0);

/**
 * People's accounts, for the platform administrator (#1679, ADR 0325): find an account, change its
 * address, or merge two accounts of one person. Hidden for a reader who is not one (the route answers 403).
 */
export function PeopleAccountsCard() {
  const { t } = useMessages();
  const [open, setOpen] = useState(false);
  const [text, setText] = useState("");
  const [q, setQ] = useState("");
  const [picked, setPicked] = useState<PlatformUser | null>(null);
  const [email, setEmail] = useState("");
  const [target, setTarget] = useState<PlatformUser | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const found = useQuery({
    queryKey: ["platform-users", q],
    queryFn: () => api.searchPlatformUsers(q),
    enabled: q.length >= 2,
    retry: false,
  });
  const change = useMutation({
    mutationFn: () => api.changePlatformUserEmail(picked!.id, email),
    onSuccess: (user) => {
      setPicked(user);
      setNotice(t("admin.people.emailChanged", { email: user.email }));
      void found.refetch();
    },
  });
  const merge = useMutation({
    mutationFn: (dryRun: boolean) =>
      api.mergePlatformUser(picked!.id, target!.id, dryRun),
    onSuccess: (report: UserMergeReport) => {
      const key = report.dry_run
        ? "admin.people.previewed"
        : "admin.people.merged";
      setNotice(
        t(key, {
          moved: total(report.moved),
          dropped: total(report.dropped),
        }),
      );
      if (!report.dry_run) {
        setPicked(null);
        setTarget(null);
        void found.refetch();
      }
    },
  });
  if (found.error instanceof ApiError && found.error.status === 403)
    return null;
  const failure = change.error ?? merge.error;
  const taken =
    failure instanceof ApiError && failure.problem.code === "email_taken";
  return (
    <Card title={t("admin.people.title")} data-testid="people-accounts">
      <p className="mb-4 text-xs text-ink-muted">{t("admin.people.note")}</p>
      {!open && (
        <Button type="button" onClick={() => setOpen(true)}>
          {t("admin.people.open")}
        </Button>
      )}
      {open && (
        <>
          <form
            className="mb-4 flex items-end gap-2"
            onSubmit={(event) => {
              event.preventDefault();
              setQ(text.trim());
            }}
          >
            <Field
              label={t("admin.people.search")}
              hint={t("admin.people.searchHint")}
            >
              {(props) => (
                <Input
                  {...props}
                  value={text}
                  onChange={(e) => setText(e.target.value)}
                />
              )}
            </Field>
            <Button type="submit">{t("admin.people.find")}</Button>
          </form>
          {found.data && found.data.items.length === 0 && (
            <p className="text-sm text-ink-muted">{t("admin.people.none")}</p>
          )}
          <ul className="divide-y divide-line text-sm">
            {found.data?.items.map((user) => (
              <li key={user.id} className="flex items-center gap-3 py-2">
                <span
                  className="min-w-0 flex-1 [overflow-wrap:anywhere]"
                  data-verbatim
                >
                  {user.email}
                </span>
                <Button
                  type="button"
                  onClick={() => {
                    if (picked && picked.id !== user.id) setTarget(user);
                    else setPicked(user);
                    setNotice(null);
                  }}
                >
                  {picked && picked.id !== user.id
                    ? t("admin.people.mergeInto")
                    : t("admin.people.use")}
                </Button>
              </li>
            ))}
          </ul>
          {found.data?.truncated && (
            <p className="mt-2 text-xs text-ink-muted">
              {t("admin.people.truncated")}
            </p>
          )}
          {picked && (
            <div className="mt-4 space-y-3 border-t border-line pt-4">
              <p className="text-sm" data-verbatim>
                {picked.email}
              </p>
              <form
                className="flex items-end gap-2"
                onSubmit={(event) => {
                  event.preventDefault();
                  change.mutate();
                }}
              >
                <Field label={t("admin.people.newEmail")}>
                  {(props) => (
                    <Input
                      {...props}
                      type="email"
                      required
                      value={email}
                      onChange={(e) => setEmail(e.target.value)}
                    />
                  )}
                </Field>
                <Button type="submit">{t("admin.people.changeEmail")}</Button>
              </form>
              {target && (
                <div className="space-y-2 text-sm">
                  <p>
                    {t("admin.people.pickSource")}:{" "}
                    <b data-verbatim>{picked.email}</b>
                  </p>
                  <p>
                    {t("admin.people.pickTarget")}:{" "}
                    <b data-verbatim>{target.email}</b>
                  </p>
                  <div className="flex gap-2">
                    <Button type="button" onClick={() => merge.mutate(true)}>
                      {t("admin.people.preview")}
                    </Button>
                    <Button type="button" onClick={() => merge.mutate(false)}>
                      {t("admin.people.merge")}
                    </Button>
                  </div>
                </div>
              )}
            </div>
          )}
          {notice && <p className="mt-3 text-sm">{notice}</p>}
          {failure && (
            <Alert tone="danger">
              {taken ? t("admin.people.taken") : failure.message}
            </Alert>
          )}
        </>
      )}
    </Card>
  );
}
