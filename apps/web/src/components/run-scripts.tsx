// SPDX-License-Identifier: Apache-2.0
"use client";

import Link from "next/link";
import { useState } from "react";
import { Provenance } from "@/components/provenance";
import { callDuration } from "@/components/run-activity";
import {
  Badge,
  Button,
  Card,
  Disclosure,
  Table,
  TBody,
  TD,
  TH,
  THead,
  TR,
  type Tone,
} from "@/components/ui";
import { humanSize } from "@/lib/artifacts";
import { intlLocale } from "@/lib/format";
import { useMessages, type MessageKey } from "@/lib/i18n";
import {
  type CallOutcome,
  outcomeOf,
  type RunScript,
  type RunScripts,
  type ScriptCall,
  shortDigest,
} from "@/lib/run-scripts";

const TONES: Record<CallOutcome, Tone> = {
  done: "succeeded",
  proposed: "waiting",
  cap: "failed",
  withheld: "failed",
  timeout: "failed",
  unreachable: "failed",
  failed: "failed",
  unknown: "neutral",
};

const LABELS: Record<CallOutcome, MessageKey> = {
  done: "partsB.runScripts.label.done",
  proposed: "partsB.runScripts.label.proposed",
  cap: "partsB.runScripts.label.cap",
  withheld: "partsB.runScripts.label.withheld",
  timeout: "partsB.runScripts.label.timeout",
  unreachable: "partsB.runScripts.label.unreachable",
  failed: "partsB.runScripts.label.failed",
  unknown: "partsB.runScripts.label.unknown",
};

const MEANINGS: Record<CallOutcome, MessageKey> = {
  done: "partsB.runScripts.meaning.done",
  proposed: "partsB.runScripts.meaning.proposed",
  cap: "partsB.runScripts.meaning.cap",
  withheld: "partsB.runScripts.meaning.withheld",
  timeout: "partsB.runScripts.meaning.timeout",
  unreachable: "partsB.runScripts.meaning.unreachable",
  failed: "partsB.runScripts.meaning.failed",
  unknown: "partsB.runScripts.meaning.unknown",
};

/** A time of day, in the rendered locale (read at render time, never at import). */
function clockTime(value: Date): string {
  return new Intl.DateTimeFormat(intlLocale(), { timeStyle: "medium" }).format(
    value,
  );
}

/**
 * The scripts a run's agent wrote to call its tools (ADR 0122 §4, S57-10): each script with its
 * digest, its text and the calls it made, in order. What the bridge relayed is the runner's own
 * record; the calls the model made itself stay in the activity above.
 */
export function RunScriptsCard({
  scripts,
  slug,
}: {
  scripts: RunScripts | null;
  slug: string;
}) {
  const { t } = useMessages();
  if (!scripts) return null;
  const calls = scripts.scripts.flatMap((script) => script.calls);
  const proposed = calls.filter(
    (call) => outcomeOf(call.statusCode) === "proposed",
  );
  const failed = calls.filter(
    (call) => TONES[outcomeOf(call.statusCode)] === "failed",
  ).length;
  return (
    <Card
      title={t("partsB.runScripts.title")}
      action={<Provenance de="observed" />}
    >
      <div className="space-y-4" data-testid="run-scripts">
        <p
          className="font-mono text-xs text-ink-muted"
          data-testid="scripts-summary"
        >
          {t(
            scripts.scripts.length === 1
              ? "partsB.runScripts.scriptsOne"
              : "partsB.runScripts.scriptsMany",
            {
              n: scripts.scripts.length,
            },
          )}{" "}
          ·{" "}
          {t(
            calls.length === 1
              ? "partsB.runScripts.bridgeCallsOne"
              : "partsB.runScripts.bridgeCallsMany",
            { n: calls.length },
          )}
          {proposed.length > 0
            ? ` · ${t("partsB.runScripts.proposed", { n: proposed.length })}`
            : ""}
          {failed > 0
            ? ` · ${t("partsB.runScripts.refusedOrFailed", { n: failed })}`
            : ""}
        </p>
        <ClientLine scripts={scripts} />
        {scripts.scripts.map((script) => (
          <ScriptBlock
            key={script.sha256 ?? "stdin"}
            script={script}
            slug={slug}
          />
        ))}
        {proposed.some((call) => call.action === null) && (
          <p
            className="text-xs text-ink-muted"
            data-testid="proposal-not-linked"
          >
            {t("partsB.runScripts.notLinkedBefore")}{" "}
            <Link
              href={`/p/${encodeURIComponent(slug)}/actions`}
              className="underline"
            >
              {t("partsB.runScripts.notLinkedLink")}
            </Link>
            {t("partsB.runScripts.notLinkedAfter")}
          </p>
        )}
      </div>
    </Card>
  );
}

function ClientLine({ scripts }: { scripts: RunScripts }) {
  const { t } = useMessages();
  const client = scripts.client;
  if (!client) return null;
  if (!client.written)
    return (
      <p className="text-sm" data-testid="tools-client">
        <Badge tone="warn">{t("partsB.runScripts.clientNotWritten")}</Badge>{" "}
        <span className="text-ink-muted">
          {t("partsB.runScripts.clientNotWrittenDetail")}
        </span>
        {client.error && (
          <span className="block font-mono text-xs text-ink-muted">
            {client.error}
          </span>
        )}
      </p>
    );
  return (
    <p className="text-sm text-ink-muted" data-testid="tools-client">
      {t(
        client.tools === 1
          ? "partsB.runScripts.clientToolsOne"
          : "partsB.runScripts.clientToolsMany",
        { n: client.tools ?? 0 },
      )}
      {client.modules.length > 0
        ? ` ${t(
            client.modules.length === 1
              ? "partsB.runScripts.inModulesOne"
              : "partsB.runScripts.inModulesMany",
            {
              n: client.modules.length,
            },
          )}`
        : ""}
      .{scripts.scripts.length === 0 && ` ${t("partsB.runScripts.noScript")}`}
      {client.error && (
        <span className="block font-mono text-xs">{client.error}</span>
      )}
    </p>
  );
}

function ScriptBlock({ script, slug }: { script: RunScript; slug: string }) {
  const { t } = useMessages();
  const label = script.sha256
    ? t("partsB.runScripts.script", { digest: shortDigest(script.sha256) })
    : t("partsB.runScripts.piped");
  return (
    <section
      aria-label={label}
      className="space-y-2 border-t border-line pt-3 first-of-type:border-t-0 first-of-type:pt-0"
      data-script={script.sha256 ?? "stdin"}
    >
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h3 className="text-sm font-semibold text-ink">
          {script.sha256 ? (
            <>
              {t("partsB.runScripts.scriptWord")}{" "}
              <span className="font-mono" title={`SHA-256 ${script.sha256}`}>
                {shortDigest(script.sha256)}
              </span>
            </>
          ) : (
            label
          )}
        </h3>
        <span className="font-mono text-xs text-ink-muted">
          {t(
            script.calls.length === 1
              ? "partsB.runScripts.callsOne"
              : "partsB.runScripts.callsMany",
            { n: script.calls.length },
          )}
          {script.bytes !== null ? ` · ${humanSize(script.bytes)}` : ""}
        </span>
      </div>
      {script.text !== null ? (
        <ScriptText text={script.text} digest={script.sha256} />
      ) : (
        <p className="text-xs text-ink-muted" data-testid="script-text-absent">
          {t("partsB.runScripts.textNotRecorded")}{" "}
          {script.sha256
            ? t("partsB.runScripts.textNotRecordedDigest")
            : t("partsB.runScripts.textNotRecordedPiped")}
        </p>
      )}
      {script.calls.length > 0 && (
        <ScriptCalls calls={script.calls} slug={slug} label={label} />
      )}
    </section>
  );
}

function ScriptText({ text, digest }: { text: string; digest: string | null }) {
  const { t } = useMessages();
  const [copied, setCopied] = useState(false);
  const lines = text.split("\n").length;
  async function copy() {
    try {
      await navigator.clipboard.writeText(text);
      setCopied(true);
    } catch {
      setCopied(false);
    }
  }
  return (
    <Disclosure
      title={t("partsB.runScripts.scriptText")}
      summary={t(
        lines === 1
          ? "partsB.runScripts.linesOne"
          : "partsB.runScripts.linesMany",
        { n: lines },
      )}
    >
      <div className="flex items-center justify-end gap-2">
        {copied && (
          <span className="text-xs text-ink-muted" role="status">
            {t("partsB.runScripts.copied")}
          </span>
        )}
        <Button
          size="sm"
          aria-label={
            digest
              ? t("partsB.runScripts.copyLabelDigest", {
                  digest: shortDigest(digest),
                })
              : t("partsB.runScripts.copyLabel")
          }
          onClick={() => void copy()}
        >
          {t("partsB.runScripts.copy")}
        </Button>
      </div>
      <pre
        className="max-h-96 overflow-auto rounded-sm bg-surface-sunken p-3 font-mono text-xs"
        data-verbatim
        data-testid="script-text"
      >
        {text}
      </pre>
    </Disclosure>
  );
}

function ScriptCalls({
  calls,
  slug,
  label,
}: {
  calls: ScriptCall[];
  slug: string;
  label: string;
}) {
  const { t } = useMessages();
  return (
    <div className="overflow-x-auto">
      <Table aria-label={t("partsB.runScripts.callsOf", { label })}>
        <THead>
          <TR>
            <TH>{t("partsB.runScripts.col.started")}</TH>
            <TH>{t("partsB.runScripts.col.tool")}</TH>
            <TH>{t("partsB.runScripts.col.status")}</TH>
            <TH align="right">{t("partsB.runScripts.col.duration")}</TH>
            <TH align="right">{t("partsB.runScripts.col.answer")}</TH>
          </TR>
        </THead>
        <TBody>
          {calls.map((call) => {
            const outcome = outcomeOf(call.statusCode);
            return (
              <TR
                key={call.seq}
                data-call-seq={call.seq}
                data-outcome={outcome}
              >
                <TD className="font-mono text-xs whitespace-nowrap text-ink-muted tabular-nums">
                  {clockTime(new Date(call.ts))}
                </TD>
                <TD>
                  <span className="font-mono text-xs break-all">
                    {call.tool}
                  </span>
                </TD>
                <TD>
                  <span
                    className="flex flex-wrap items-center gap-2"
                    title={t(MEANINGS[outcome])}
                  >
                    <Badge tone={TONES[outcome]}>
                      {t(LABELS[outcome])}
                      {call.statusCode !== null ? ` · ${call.statusCode}` : ""}
                    </Badge>
                    {outcome === "proposed" && call.action && (
                      <Link
                        href={`/p/${encodeURIComponent(slug)}/actions/${call.action}`}
                        className="text-xs underline"
                      >
                        {t("partsB.runScripts.openProposal")}
                      </Link>
                    )}
                  </span>
                </TD>
                <TD
                  align="right"
                  className="font-mono text-xs whitespace-nowrap tabular-nums"
                >
                  {callDuration(call.durationMs ?? undefined)}
                </TD>
                <TD
                  align="right"
                  className="font-mono text-xs whitespace-nowrap tabular-nums"
                >
                  {call.responseBytes !== null
                    ? humanSize(call.responseBytes)
                    : "—"}
                </TD>
              </TR>
            );
          })}
        </TBody>
      </Table>
    </div>
  );
}
