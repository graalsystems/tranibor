// SPDX-License-Identifier: Apache-2.0
"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useState } from "react";
import { ChangeList } from "@/components/ask/change-list";
import { sayLabel, sayOwn, sayPhrase, sayTitle, unmarked } from "@/components/ask/phrase";
import { Alert, Badge, Button, Card, ErrorNote, Field, Input, Select, TBody, TD, TH, THead, TR, Table, Textarea, buttonClasses } from "@/components/ui";
import { useSourceTitle } from "@/components/source-name";
import { unsentForAccount } from "@/lib/assistants";
import { assistantsApi } from "@/lib/assistants-api";
import { connectHref } from "@/lib/connect-return";
import { ApiError } from "@/lib/api";
import { clockOrDate, dayAndTime, fullDate, shortDate } from "@/lib/format";
import { CATALOGUES, useMessages, type MessageKey } from "@/lib/i18n";
import type { ActionCell, ActionFormField, ActionGroup, ActionLine, ActionPreview, ActionTable, RecipeView, ReplacedProposal, ScriptChange } from "@tranibor/contracts/api";
import type { ConversationAction } from "@/lib/assistants-api";

/** What the person changed on the form, as the confirm route takes it (`ConversationActionConfirmation`). */
export interface ProposalEdits {
  title?: string;
  fields: Record<string, unknown>;
}

/**
 * The quick reasons of a cancellation. The reason KEPT on the action is the English text, whatever the
 * language of the screen, so that what is stored does not depend on who clicked.
 */
const QUICK_REASONS: readonly MessageKey[] = ["proposal.reasonNotNow", "proposal.reasonWrongProject", "proposal.reasonWrongDetails"];

const REASON_MAX = 500;

function isEmpty(value: unknown): boolean {
  return value === undefined || value === null || value === "";
}

function FormControl({ field, value, onChange }: { field: ActionFormField; value: unknown; onChange: (next: unknown) => void }) {
  return (
    <Field label={`${field.label}${field.required ? " *" : ""}`} hint={field.description ?? undefined}>
      {(props) => {
        if (field.options && field.options.length > 0) {
          return (
            <Select {...props} value={isEmpty(value) ? "" : String(value)} onChange={(e) => onChange(optionOf(field, e.target.value))}>
              {!field.required && <option value="" />}
              {field.options.map((option) => (
                <option key={String(option)} value={String(option)}>
                  {String(option)}
                </option>
              ))}
            </Select>
          );
        }
        if (field.type === "boolean") {
          return <input {...props} type="checkbox" checked={value === true} onChange={(e) => onChange(e.target.checked)} />;
        }
        if (field.type === "integer" || field.type === "number") {
          return (
            <Input
              {...props}
              type="number"
              value={isEmpty(value) ? "" : String(value)}
              onChange={(e) => onChange(e.target.value === "" ? undefined : Number(e.target.value))}
            />
          );
        }
        if (field.format === "date") {
          return <Input {...props} type="date" value={isEmpty(value) ? "" : String(value)} onChange={(e) => onChange(e.target.value)} />;
        }
        return <Textarea {...props} className="min-h-10" rows={2} value={isEmpty(value) ? "" : String(value)} onChange={(e) => onChange(e.target.value)} />;
      }}
    </Field>
  );
}

function optionOf(field: ActionFormField, text: string): unknown {
  if (text === "") return undefined;
  return field.options?.find((option) => String(option) === text) ?? text;
}

/**
 * What a make proposal changes in a recipe's script (ADR 0341 §2, S102-17): the assistant's sentence, then the
 * diff the SERVER computed from the latest script, collapsed until the person opens it.
 */
function ScriptChangeView({ change }: { change: ScriptChange }) {
  const { t } = useMessages();
  return (
    <div className="mt-2 space-y-1 text-sm" data-testid="script-change">
      {change.summary && (
        <p>
          <span className="text-ink-muted">{t("proposal.scriptChange")}</span> {change.summary}
        </p>
      )}
      {change.diff && (
        <details className="text-xs" data-testid="script-diff">
          <summary className="cursor-pointer">{t("proposal.scriptDiff")}</summary>
          {change.artifact && change.version != null && (
            <p className="mt-1 text-ink-muted">{t("proposal.scriptDiffOf", { artifact: change.artifact, version: String(change.version) })}</p>
          )}
          <pre className="mt-1 max-h-80 overflow-auto rounded border border-line p-2 font-mono whitespace-pre">{change.diff}</pre>
          {change.truncated && <p className="mt-1 text-ink-muted">{t("proposal.scriptDiffCut")}</p>}
        </details>
      )}
    </div>
  );
}

/**
 * What a proposed make would do (S63-153): the sources its script reads, its form with the values it would run
 * with, and the script, folded. Two proposals of one make may share their title and question; they differ here.
 */
function RecipeViewBlock({ recipe }: { recipe: RecipeView }) {
  const { t } = useMessages();
  const titleOf = useSourceTitle();
  const reads = recipe.reads ?? [];
  const parameters = recipe.parameters ?? [];
  return (
    <div className="mt-2 space-y-1 text-sm" data-testid="proposal-recipe">
      <dl className="space-y-1">
        <div className="flex flex-wrap gap-x-2" data-testid="recipe-reads">
          <dt className="text-ink-muted">{t("proposal.recipeReads")}</dt>
          <dd>
            {reads.length === 0
              ? t("proposal.recipeReadsNone")
              : reads.map((read) => `${titleOf(read.connector)} (${read.operations.join(", ")})`).join(" · ")}
          </dd>
        </div>
        {parameters.length > 0 && (
          <div data-testid="recipe-form">
            <dt className="text-ink-muted">{t("proposal.recipeForm")}</dt>
            <dd>
              <ul className="ml-4 list-disc">
                {parameters.map((field) => (
                  <li key={field.name}>
                    {field.label}: {field.value === "" ? t("proposal.recipeNoValue") : field.value}
                  </li>
                ))}
              </ul>
            </dd>
          </div>
        )}
      </dl>
      {recipe.script && (
        <details className="text-xs" data-testid="recipe-script">
          <summary className="cursor-pointer">{t("proposal.recipeScript")}</summary>
          <pre className="mt-1 max-h-80 overflow-auto rounded border border-line p-2 font-mono whitespace-pre">{recipe.script}</pre>
          {recipe.script_truncated && <p className="mt-1 text-ink-muted">{t("proposal.recipeScriptCut")}</p>}
        </details>
      )}
    </div>
  );
}

const WOULD_CHANGE = "label.would_change";

const GONE = "rounded-sm bg-failed-soft px-1 text-failed-ink line-through decoration-1";
const COME = "rounded-sm bg-succeeded-soft px-1 text-succeeded-ink no-underline";
/** Past this, the two values of a change are read one under the other. */
const SIDE_BY_SIDE = 60;

type Effect = NonNullable<ActionPreview["effect"]>;

/** A value, and before it the one it replaces: struck then marked, and said to who does not see the colours (S63-187). */
function Difference({ before, children, stacked }: { before: string; children: string; stacked: boolean }) {
  const { t } = useMessages();
  const box = stacked ? "block w-fit max-w-full" : "";
  return (
    <span data-testid="proposal-difference">
      <span className="sr-only">{t("proposal.before")} </span>
      <del className={`${GONE} ${box}`}>{before}</del>
      {stacked ? (
        <span className="block h-1" />
      ) : (
        <span aria-hidden className="mx-1.5 text-ink-muted">
          →
        </span>
      )}
      <span className="sr-only"> {t("proposal.after")} </span>
      <ins className={`${COME} ${box}`}>{children}</ins>
    </span>
  );
}

function ChangedValue({ line }: { line: ActionLine | ActionCell }) {
  const { t, locale } = useMessages();
  const value = sayOwn(locale, "value_phrase" in line ? sayPhrase(t, line.value_phrase, line.value) : line.value, line.value_i18n);
  if (line.before == null) return <>{value}</>;
  const before = sayOwn(locale, line.before, line.before_i18n);
  const long = before.length + value.length > SIDE_BY_SIDE || /\n/.test(before + value);
  return (
    <Difference before={before} stacked={long}>
      {value}
    </Difference>
  );
}

const SIGN: Record<Effect, string> = { create: "+", change: "~", delete: "−" };
const SIGNED: Record<Effect, string> = { create: "text-succeeded-ink", change: "text-ink-muted", delete: "text-failed-ink" };
const ROW: Record<Effect, string> = { create: "bg-succeeded-soft", change: "", delete: "bg-failed-soft" };

/** Several records of one write, a row each, as a difference is read: what comes, what goes, what changes (S63-187). */
function PreviewTable({ table, effect }: { table: ActionTable; effect: Effect | undefined }) {
  const { t, locale } = useMessages();
  return (
    <div className="mt-2 max-h-96 overflow-y-auto rounded border border-line" data-testid="proposal-table">
      <Table>
        <THead>
          <TR>
            {effect && (
              <TH className="w-6">
                <span className="sr-only">{t("proposal.effect")}</span>
              </TH>
            )}
            {table.columns.map((column, index) => (
              <TH key={`${column.label}-${index}`}>{sayOwn(locale, column.label, column.label_i18n)}</TH>
            ))}
          </TR>
        </THead>
        <TBody>
          {table.rows.map((row, at) => (
            <TR key={at} className={effect && ROW[effect]}>
              {effect && (
                <TD className={`font-mono ${SIGNED[effect]}`}>
                  <span aria-hidden>{SIGN[effect]}</span>
                  <span className="sr-only">{t(`proposal.effect.${effect}`)}</span>
                </TD>
              )}
              {row.map((cell, index) => (
                <TD key={index} className="break-words whitespace-pre-wrap">
                  <ChangedValue line={cell} />
                </TD>
              ))}
            </TR>
          ))}
        </TBody>
      </Table>
    </div>
  );
}

/** The lines of a card, the labels in one column. What a source would change, said field by field, is told once
 * by its heading, not on each line. */
function PreviewLines({ lines }: { lines: readonly ActionLine[] }) {
  const { t, locale } = useMessages();
  const said = lines.filter((line) => line.label_key !== WOULD_CHANGE);
  const changes = lines.filter((line) => line.label_key === WOULD_CHANGE);
  const list = (shown: readonly ActionLine[]) => (
    <dl className="grid grid-cols-1 gap-x-4 gap-y-1 text-sm sm:grid-cols-[minmax(6rem,max-content)_minmax(0,1fr)]">
      {shown.map((line, index) => (
        <div key={`${line.label}-${index}`} className="contents">
          <dt className="text-ink-muted">
            {line.label_key === WOULD_CHANGE
              ? (line.label_params?.field ?? line.label)
              : sayOwn(locale, sayLabel(t, line.label_key, line.label, line.label_params), line.label_i18n)}
          </dt>
          <dd className="max-h-80 min-w-0 overflow-auto break-words whitespace-pre-wrap">
            <ChangedValue line={line} />
          </dd>
        </div>
      ))}
    </dl>
  );
  return (
    <div className="mt-2 space-y-2">
      {said.length > 0 && list(said)}
      {changes.length > 0 && (
        <div data-testid="proposal-changes">
          <p className="mb-1 text-xs text-ink-muted">{t("ask.phrase.label.what_would_change")}</p>
          {list(changes)}
        </div>
      )}
    </div>
  );
}

/** What a write does to a list: each thing once, under what is done to it, with how many (S63-186). */
function PreviewGroups({ groups }: { groups: readonly ActionGroup[] }) {
  const { locale } = useMessages();
  return (
    <div className="mt-2 space-y-2 text-sm" data-testid="proposal-groups">
      {groups.map((group, index) => (
        <section key={`${group.title}-${index}`}>
          <p className="font-medium">
            {sayOwn(locale, group.title, group.title_i18n)} <Badge dot={false}>{group.items.length}</Badge>
          </p>
          <ul className="mt-1 max-h-64 list-disc overflow-auto pl-5">
            {group.items.map((item, at) => (
              <li key={`${item}-${at}`} className="break-words">
                {item}
              </li>
            ))}
          </ul>
        </section>
      ))}
    </div>
  );
}

/** The proposal a make proposed again replaced (S63-153): "Replaces the proposal of 10:36". */
function ReplacesNote({ replaced }: { replaced: ReplacedProposal }) {
  const { t } = useMessages();
  return (
    <p className="mt-1 text-xs text-ink-muted" data-testid="proposal-replaces">
      {t("proposal.replaces", { when: clockOrDate(replaced.proposed_at) })}
    </p>
  );
}

/** The receipt of an executed action: "Created LEG-88 · Open", in the person's language (S63-96). */
export function ProposalReceipt({ action }: { action: ConversationAction }) {
  const { t, locale } = useMessages();
  if (!action.receipt) return null;
  return (
    <span data-testid="proposal-receipt">
      {sayPhrase(t, action.receipt.phrase, action.receipt.text, locale)}
      {action.receipt.href && (
        <>
          {" · "}
          <Link href={action.receipt.href}>{t("proposal.open")}</Link>
        </>
      )}
    </span>
  );
}

/** The receipts shown before the older ones fold. */
const RECEIPTS_SHOWN = 3;

/**
 * What the discussion did, the latest first, each line with when it was done. A long discussion's older
 * receipts fold, never a single one: the fold would take the place of the line it hides.
 */
export function ProposalReceipts({ done }: { done: readonly ConversationAction[] }) {
  const { t } = useMessages();
  const when = (a: ConversationAction) => a.executed_at ?? a.created_at;
  const latest = [...done].sort((a, b) => Date.parse(when(b)) - Date.parse(when(a)));
  const shown = latest.length > RECEIPTS_SHOWN + 1 ? RECEIPTS_SHOWN : latest.length;
  const lines = (actions: readonly ConversationAction[]) => (
    <ul className="space-y-1 text-sm">
      {actions.map((a) => (
        <li key={a.id} className="flex flex-wrap gap-x-2">
          <time dateTime={when(a)} title={fullDate(when(a))} className="shrink-0 text-ink-muted">
            {shortDate(when(a))}
          </time>
          <span className="min-w-0 flex-1 basis-60">
            <ProposalReceipt action={a} />
          </span>
        </li>
      ))}
    </ul>
  );
  return (
    <Card padding="sm" title={t("proposal.doneHeading")}>
      {lines(latest.slice(0, shown))}
      {shown < latest.length && (
        <details className="mt-1 text-sm" data-testid="receipts-earlier">
          <summary className="cursor-pointer text-ink-muted">{t("proposal.doneEarlier", { n: latest.length - shown })}</summary>
          <div className="mt-1">{lines(latest.slice(shown))}</div>
        </details>
      )}
    </Card>
  );
}

/**
 * A proposal of the assistant, in plain words: the preview the SERVER built (never a tool name nor JSON), the
 * form when the proposal has one, ONE Confirm and a Cancel that offers quick reasons. Nothing is done until
 * Confirm; there is no batch control: three proposals are three cards (ADR 0158, amended, S63-63). What the
 * server wrote is said through the catalogue from its keys, and a proposal drafted after a restricted read
 * shows the mark in the person's language, never the summary's English one (S63-96).
 */
/** The tool a proposed make revises, when its discussion made one (`target.revises`, ADR 0341 §3). */
function revisedTool(action: ConversationAction): string | null {
  const revises = action.kind === "launch" && action.status === "proposed" ? action.target?.revises : null;
  const artifact = revises && typeof revises === "object" ? (revises as Record<string, unknown>).artifact : null;
  return typeof artifact === "string" && artifact !== "" ? artifact : null;
}

/**
 * "Replay on the last run" (S102-18): the proposed script runs on the recorded answers of the tool's last run,
 * before the person confirms it. Nothing is read from a source or written; its figures come back beside that
 * run's in the discussion.
 */
function ReplayOnLastRun({ action }: { action: ConversationAction }) {
  const { t } = useMessages();
  const artifact = revisedTool(action);
  const [started, setStarted] = useState<string | null>(null);
  const [failed, setFailed] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  if (!artifact) return null;
  async function replay(id: string) {
    setBusy(true);
    setFailed(null);
    try {
      setStarted((await assistantsApi.replayArtifact(id, { action: action.id })).key);
    } catch (cause) {
      setFailed(cause instanceof Error ? cause.message : t("proposal.refused"));
    } finally {
      setBusy(false);
    }
  }
  return (
    <div className="mt-2 space-y-1" data-testid="proposal-replay">
      <Button size="sm" tone="default" disabled={busy || started !== null} onClick={() => void replay(artifact)}>
        {t("proposal.replay")}
      </Button>
      {started && <p className="text-xs text-ink-muted">{t("proposal.replayStarted", { key: started })}</p>}
      {failed && <ErrorNote>{failed}</ErrorNote>}
    </div>
  );
}

/** The project a proposed skill may be kept for, instead of its person alone (S109-11): `target.project`. */
function skillProject(action: ConversationAction): string | null {
  const project = action.operation === "create_skill" ? action.target?.project : null;
  return typeof project === "string" && project !== "" ? project : null;
}

/** A 409 of a decision that came too late, in the person's language; any other refusal says its own words. */
const TOO_LATE: Readonly<Record<string, MessageKey>> = {
  action_expired: "proposal.expired",
  action_ask_again: "proposal.expiredAsk",
  action_superseded: "proposal.replacedSince",
  action_replaced: "proposal.replacedSince",
  action_executed: "proposal.alreadyDone",
  action_refused: "proposal.alreadyCancelled",
};

export function ProposalCard({
  action,
  onConfirm,
  onCancel,
  onProposeAgain,
}: {
  action: ConversationAction;
  /** Confirms; `edits` is sent when the card has a form (the server validates it again). */
  onConfirm: (edits?: ProposalEdits) => Promise<unknown>;
  /** Cancels with a reason (kept on the action). */
  onCancel: (reason: string) => Promise<unknown>;
  /** Proposes an expired action again; the button shows when the action's `renewal` is `available`. */
  onProposeAgain?: () => Promise<unknown>;
}) {
  const { t, locale } = useMessages();
  const pathname = usePathname();
  const preview = action.preview;
  const form = preview?.form ?? null;
  const unsent = unsentForAccount(action);
  const titleOf = useSourceTitle();
  const here = pathname ? `${pathname}${typeof window === "undefined" ? "" : window.location.search}` : null;
  const [formTitle, setFormTitle] = useState(form?.title ?? "");
  const [values, setValues] = useState<Record<string, unknown>>(() => Object.fromEntries((form?.fields ?? []).map((f) => [f.name, f.value])));
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [asking, setAsking] = useState(false);
  const [other, setOther] = useState(false);
  const [text, setText] = useState("");
  const forProject = skillProject(action);
  const [scope, setScope] = useState(String(action.arguments?.scope ?? "personal"));

  const restricted = preview?.restricted === true || action.tainted_restricted === true;
  const title = preview ? sayTitle(t, locale, preview) : sayPhrase(t, action.summary_phrase, unmarked(action.summary, action.tainted_restricted), locale);
  const warnings = (preview?.warnings ?? []).map((english, index) => sayPhrase(t, preview?.warning_phrases?.[index], english));

  const complete = !form || (formTitle.trim() !== "" && form.fields.every((f) => !f.required || !isEmpty(values[f.name])));

  async function run(step: () => Promise<unknown>) {
    setBusy(true);
    setError(null);
    try {
      await step();
    } catch (cause) {
      const late = cause instanceof ApiError && cause.problem.code ? TOO_LATE[cause.problem.code] : undefined;
      setError(late ? t(late) : cause instanceof Error ? cause.message : t("proposal.refused"));
      setBusy(false);
    }
  }

  const confirm = () =>
    run(() =>
      onConfirm(
        form
          ? { title: formTitle.trim(), fields: Object.fromEntries(Object.entries(values).filter(([, v]) => !isEmpty(v))) }
          : forProject
            ? { fields: { scope } }
            : undefined,
      ),
    );
  const cancel = (reason: string) => run(() => onCancel(reason));

  if (action.status === "expired") {
    const again = action.renewal === "available" && onProposeAgain;
    return (
      <Card padding="sm" eyebrow={t("proposal.expiredEyebrow")} title={title} data-testid="proposal-expired">
        <p className="mt-1 text-sm text-ink-muted">{t(again ? "proposal.expiredAgain" : "proposal.expiredAsk")}</p>
        {error && <ErrorNote>{error}</ErrorNote>}
        <div className="mt-3 flex flex-wrap items-center gap-2">
          {again && (
            <Button size="sm" tone="primary" disabled={busy} onClick={() => void run(again)}>
              {t("proposal.proposeAgain")}
            </Button>
          )}
          <Button size="sm" tone="default" disabled={busy} onClick={() => void cancel(CATALOGUES.en["proposal.reasonExpired"])}>
            {t("proposal.remove")}
          </Button>
        </div>
      </Card>
    );
  }

  return (
    <Card padding="sm" eyebrow={t("proposal.needsOk")} title={title} data-testid="proposal-card">
      {!preview && (
        <>
          <details className="mt-2 text-xs">
            <summary className="cursor-pointer">{t("proposal.details")}</summary>
            <ChangeList data={action.arguments} />
          </details>
          <ChangeList data={action.diff} label={t("ask.changeWhat")} testId="action-diff" />
        </>
      )}
      <p className="mt-1 text-xs text-ink-muted">
        {t("proposal.safe")}
        {action.status === "proposed" && action.expires_at && (
          <span title={fullDate(action.expires_at)}> {t("proposal.until", { when: dayAndTime(action.expires_at) })}</span>
        )}
      </p>
      {preview?.replaces && <ReplacesNote replaced={preview.replaces} />}
      {preview && preview.lines.length > 0 && <PreviewLines lines={preview.lines} />}
      {preview?.table && <PreviewTable table={preview.table} effect={preview.effect} />}
      {preview?.groups && preview.groups.length > 0 && <PreviewGroups groups={preview.groups} />}
      {preview?.details && preview.details.length > 0 && (
        <details className="mt-2 text-xs" data-testid="proposal-details">
          <summary className="cursor-pointer text-ink-muted">{t("proposal.details")}</summary>
          <PreviewLines lines={preview.details} />
        </details>
      )}
      {preview?.script_change && <ScriptChangeView change={preview.script_change} />}
      {preview?.recipe && <RecipeViewBlock recipe={preview.recipe} />}
      {forProject && (
        <div className="mt-3">
          <Field label={t("proposal.skillOwner")}>
            {(props) => (
              <Select {...props} value={scope} disabled={busy} onChange={(e) => setScope(e.target.value)}>
                <option value="personal">{t("proposal.skillOwnerMe")}</option>
                <option value="project">{t("proposal.skillOwnerProject", { project: forProject })}</option>
              </Select>
            )}
          </Field>
        </div>
      )}
      {form && (
        <fieldset className="mt-3 space-y-2" disabled={busy}>
          <legend className="text-xs text-ink-muted">{t("proposal.formLegend")}</legend>
          <Field label={`${t("proposal.titleField")} *`}>
            {(props) => <Input {...props} value={formTitle} maxLength={form.title_max} onChange={(e) => setFormTitle(e.target.value)} />}
          </Field>
          {form.fields.map((field) => (
            <FormControl key={field.name} field={field} value={values[field.name]} onChange={(next) => setValues((all) => ({ ...all, [field.name]: next }))} />
          ))}
        </fieldset>
      )}
      {restricted && (
        <p className="mt-2">
          <Badge tone="warn">{t("proposal.restricted")}</Badge>
        </p>
      )}
      {warnings.map((warning, index) => (
        <Alert key={`${index}-${warning}`} tone="warn" className="mt-2">
          {warning}
        </Alert>
      ))}
      {unsent && (
        <Alert tone="warn" className="mt-2">
          <div data-testid="proposal-not-connected" className="flex flex-wrap items-center justify-between gap-2">
            <p className="text-sm">{t("proposal.notSentConnect", { name: titleOf(unsent.connector) })}</p>
            <Link href={connectHref(unsent.href, here)} className={buttonClasses("secondary", "sm")}>
              {t("ask.connectAction", { name: titleOf(unsent.connector) })}
            </Link>
          </div>
        </Alert>
      )}
      {error && <ErrorNote>{error}</ErrorNote>}
      <ReplayOnLastRun action={action} />
      <div className="mt-3 flex flex-wrap items-center gap-2">
        <Button size="sm" tone="primary" disabled={busy || !complete} onClick={() => void confirm()}>
          {t("proposal.confirm")}
        </Button>
        {!asking && (
          <Button size="sm" tone="default" disabled={busy} onClick={() => setAsking(true)}>
            {t("proposal.cancel")}
          </Button>
        )}
      </div>
      {asking && (
        <div role="group" aria-label={t("proposal.cancelWhy")} className="mt-2 space-y-2 rounded border border-line p-2" data-testid="cancel-reasons">
          <p className="text-xs text-ink-muted">{t("proposal.cancelWhy")}</p>
          <div className="flex flex-wrap gap-2">
            {QUICK_REASONS.map((key) => (
              <Button key={key} size="sm" tone="default" disabled={busy} onClick={() => void cancel(CATALOGUES.en[key])}>
                {t(key)}
              </Button>
            ))}
            {!other && (
              <Button size="sm" tone="default" disabled={busy} onClick={() => setOther(true)}>
                {t("proposal.reasonOther")}
              </Button>
            )}
            <Button size="sm" tone="default" disabled={busy} onClick={() => { setAsking(false); setOther(false); }}>
              {t("proposal.back")}
            </Button>
          </div>
          {other && (
            <div className="space-y-2">
              <Field label={t("proposal.otherLabel")}>
                {(props) => <Textarea {...props} className="min-h-16" maxLength={REASON_MAX} value={text} onChange={(e) => setText(e.target.value)} />}
              </Field>
              <Button size="sm" tone="default" disabled={busy || text.trim() === ""} onClick={() => void cancel(text.trim())}>
                {t("proposal.otherSend")}
              </Button>
            </div>
          )}
        </div>
      )}
    </Card>
  );
}
