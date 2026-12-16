// SPDX-License-Identifier: Apache-2.0
"use client";

import { useState } from "react";
import { ObjectFields } from "@/components/object-fields";
import { Button, ErrorNote, Field, Input } from "@/components/ui";
import type { MemorySpace } from "@/lib/assistants-api";
import { useMessages } from "@/lib/i18n";
import { emptyRow, objectOf, rowsOf } from "@/lib/object-fields";

/** Confirm and Reject, the two decisions on a proposal. */
export function Decide({
  onConfirm,
  onReject,
}: {
  onConfirm: () => void;
  onReject: () => void;
}) {
  const { t } = useMessages();
  return (
    <span className="flex gap-1">
      <Button size="sm" tone="primary" onClick={onConfirm}>
        {t("assistants.common.confirm")}
      </Button>
      <Button size="sm" tone="default" onClick={onReject}>
        {t("assistants.common.reject")}
      </Button>
    </span>
  );
}

type AddBody = {
  action: "add";
  content?: string;
  document?: Record<string, unknown>;
};

/**
 * Adds what a person or the owners write themselves: a fact's text, or a whole profile, one row per entry. A profile
 * written here replaces the one in force (the API keeps the former as a version): the form starts from `profile`.
 */
export function AddToMemory({
  kind,
  askSubject = false,
  profile,
  onAdd,
}: {
  kind: MemorySpace["kind"];
  /** The profile in force, when the form knows whose it is. */
  profile?: Record<string, unknown>;
  /** A `user_subject` space is written under one subject's key. */
  askSubject?: boolean;
  onAdd: (body: AddBody, subject?: string) => Promise<unknown>;
}) {
  const { t } = useMessages();
  const [text, setText] = useState("");
  const [rows, setRows] = useState(() => (profile ? rowsOf(profile) : [emptyRow()]));
  const [subject, setSubject] = useState("");
  const read = objectOf(rows);
  const document = "value" in read && Object.keys(read.value).length > 0 ? read.value : null;
  const [error, setError] = useState<string | null>(null);
  async function add() {
    setError(null);
    if (kind === "profile" && !document) return;
    const body: AddBody = document && kind === "profile" ? { action: "add", document } : { action: "add", content: text.trim() };
    if (askSubject && !subject.trim()) {
      setError(t("assistants.memoryAdd.nameSubject"));
      return;
    }
    try {
      await onAdd(body, askSubject ? subject.trim() : undefined);
      setText("");
      if (!profile) setRows([emptyRow()]);
    } catch (cause) {
      setError(
        cause instanceof Error ? cause.message : t("assistants.common.refused"),
      );
    }
  }
  return (
    <div className="space-y-2" data-testid="memory-add">
      {askSubject && (
        <Field label={t("assistants.memoryAdd.subjectKey")}>
          {(p) => (
            <Input
              {...p}
              value={subject}
              onChange={(e) => setSubject(e.target.value)}
            />
          )}
        </Field>
      )}
      {kind === "facts" ? (
        <Field label={t("assistants.memoryAdd.addFact")}>
          {(p) => <Input {...p} value={text} onChange={(e) => setText(e.target.value)} />}
        </Field>
      ) : (
        <>
          <ObjectFields
            label={t(profile ? "assistants.memoryAdd.editProfile" : "assistants.memoryAdd.addProfile")}
            rows={rows}
            onChange={setRows}
          />
          <p className="text-xs text-ink-muted">{t("assistants.memoryAdd.replaces")}</p>
        </>
      )}
      {error && <ErrorNote>{error}</ErrorNote>}
      <Button
        size="sm"
        tone="primary"
        disabled={kind === "facts" ? !text.trim() : !document}
        onClick={() => void add()}
      >
        {t(kind === "profile" && profile ? "assistants.memoryAdd.save" : "assistants.common.add")}
      </Button>
    </div>
  );
}

/** The profile in force among the versions of one store. */
export const profileInForce = (
  profiles: { version: number; status: string; document: Record<string, unknown> }[] | undefined,
) => profiles?.find((p) => p.status === "active");
