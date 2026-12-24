// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery } from "@tanstack/react-query";
import { PanelRightClose, PanelRightOpen } from "lucide-react";
import { useId, useState, type ReactNode } from "react";
import { importedBy, requirementLines, SOURCE_DIR } from "@/lib/agent-files";
import { api } from "@/lib/api";
import { humanSize } from "@/lib/artifacts";
import { useMessages, type MessageKey } from "@/lib/i18n";
import type { AgentSpec, HostedRuntime, HostedSource } from "@/lib/types";
import { runStatusWord } from "@/lib/statuses";

/**
 * The right pane of an agent's Contents tab (S90-24), "What it is": the facts of the version shown, from what the
 * API already serves — its kind and runtime, a hosted agent's entry point, protocols and port, its source zip
 * (digest, files, size) and the dependencies it declares, the image the platform built, the NAMES of its
 * environment variables (never their values, though the contract says they are not secret), and which of the
 * open Python files import the file shown. It folds; whether it is folded is remembered by this browser.
 */

export const FACTS_FOLDED = "tranibor.agent-contents.facts-folded";

function readFolded(): boolean {
  try {
    return typeof window !== "undefined" && window.localStorage.getItem(FACTS_FOLDED) === "1";
  } catch {
    return false;
  }
}

type Kind = "prompt" | "voice" | "code" | "hostedZip" | "hostedImage" | "remote" | "backend";

const KIND: Record<Kind, MessageKey> = {
  prompt: "agents.contents.facts.kind.prompt",
  voice: "agents.contents.facts.kind.voice",
  code: "agents.contents.facts.kind.code",
  hostedZip: "agents.contents.facts.kind.hostedZip",
  hostedImage: "agents.contents.facts.kind.hostedImage",
  remote: "agents.contents.facts.kind.remote",
  backend: "agents.contents.facts.kind.backend",
};

function kindOf(spec: AgentSpec, remote: boolean): Kind {
  const runtime = spec.runtime;
  if (remote || runtime?.kind === "a2a") return "remote";
  if (runtime?.kind === "hosted") return (runtime as HostedRuntime).source.type === "zip" ? "hostedZip" : "hostedImage";
  if (runtime?.kind === "code" || runtime?.kind === "prompt" || runtime?.kind === "voice") return runtime.kind;
  return "backend";
}

function Fact({ label, children, testId }: { label: string; children: ReactNode; testId?: string }) {
  return (
    <div className="space-y-0.5" data-testid={testId}>
      <dt className="text-ink-muted">{label}</dt>
      <dd className="break-words font-mono text-ink">{children}</dd>
    </div>
  );
}

/** The pinned and unpinned lines of a zip's `requirements.txt`, read through the source route. */
function Requirements({ org, slug, version }: { org: string; slug: string; version: number }) {
  const { t } = useMessages();
  const read = useQuery({
    queryKey: ["agent-source-file", org, slug, version, "requirements.txt"],
    queryFn: () => api.agentSourceFile(org, slug, version, "requirements.txt"),
    retry: false,
    staleTime: Infinity,
  });
  if (!read.data?.text) return null;
  const lines = requirementLines(read.data.text);
  return (
    <ul className="mt-1 space-y-0.5" data-testid="facts-requirements">
      {lines.map(({ line, pinned }) => (
        <li key={line}>
          {line}
          {!pinned && <span className="ml-1 font-sans text-warn">{t("agents.contents.facts.unpinned")}</span>}
        </li>
      ))}
    </ul>
  );
}

export function AgentFacts({
  org,
  slug,
  version,
  spec,
  remote,
  source,
  selected,
  openTexts,
}: {
  org: string;
  slug: string;
  version: number;
  spec: AgentSpec;
  remote: boolean;
  source: HostedSource | undefined;
  selected: string;
  /** The text of each Python file of the zip open in a tab, by its path in the zip. */
  openTexts: ReadonlyMap<string, string>;
}) {
  const { t } = useMessages();
  const id = useId();
  const [folded, setFolded] = useState(readFolded);
  const toggle = () => {
    const next = !folded;
    setFolded(next);
    try {
      window.localStorage.setItem(FACTS_FOLDED, next ? "1" : "0");
    } catch {
      // A browser that refuses storage still folds the panel, for this page.
    }
  };
  const kind = kindOf(spec, remote);
  const runtime = spec.runtime;
  const hosted = runtime?.kind === "hosted" ? (runtime as HostedRuntime) : undefined;
  const zip = hosted?.source.type === "zip" ? hosted.source : undefined;
  const env = Object.keys(hosted?.env ?? {}).sort();
  const inZip = selected.startsWith(`${SOURCE_DIR}/`) ? selected.slice(SOURCE_DIR.length + 1) : null;
  const importers =
    inZip?.endsWith(".py") === true ? importedBy(inZip, openTexts).map((path) => `${SOURCE_DIR}/${path}`) : null;
  return (
    <aside
      className={`border-t border-line bg-surface-muted md:border-l md:border-t-0 ${folded ? "" : "md:w-72"}`}
      aria-label={t("agents.contents.facts.title")}
      data-testid="agent-facts"
    >
      <div className="flex items-center justify-between gap-2 px-2 py-1.5">
        {!folded && <h3 className="text-xs font-semibold text-ink">{t("agents.contents.facts.title")}</h3>}
        <button
          type="button"
          aria-expanded={!folded}
          aria-controls={`${id}-facts`}
          aria-label={t(folded ? "agents.contents.facts.show" : "agents.contents.facts.hide")}
          title={t(folded ? "agents.contents.facts.show" : "agents.contents.facts.hide")}
          className="rounded p-1 text-ink-muted hover:bg-surface hover:text-ink focus-visible:ring-2 focus-visible:ring-focus"
          onClick={toggle}
        >
          {folded ? <PanelRightOpen aria-hidden className="size-4" /> : <PanelRightClose aria-hidden className="size-4" />}
        </button>
      </div>
      <dl id={`${id}-facts`} hidden={folded} className="space-y-2 px-3 pb-3 text-xs">
        <Fact label={t("agents.contents.facts.kind")} testId="facts-kind">
          <span className="font-sans">{t(KIND[kind])}</span>
        </Fact>
        {zip && <Fact label={t("agents.contents.facts.runtime")}>{zip.runtime}</Fact>}
        {hosted?.source.type === "image" && (
          <Fact label={t("agents.contents.facts.image")}>
            {hosted.source.digest ? `${hosted.source.ref.split("@")[0]}@${hosted.source.digest}` : hosted.source.ref}
          </Fact>
        )}
        {runtime?.kind === "code" && <Fact label={t("agents.contents.facts.image")}>{runtime.image}</Fact>}
        {zip && (
          <Fact label={t("agents.contents.facts.entryPoint")} testId="facts-entry-point">
            {zip.entry_point.join(" ")}
          </Fact>
        )}
        {runtime?.kind === "code" && (
          <Fact label={t("agents.contents.facts.entryPoint")} testId="facts-entry-point">
            {runtime.command.join(" ")}
          </Fact>
        )}
        {hosted && (
          <Fact label={t("agents.contents.facts.protocols")} testId="facts-protocols">
            {(hosted.protocols ?? ["responses"]).join(", ")} · {t("agents.contents.facts.port", { port: hosted.port ?? 8088 })}
          </Fact>
        )}
        {zip && (
          <Fact label={t("agents.contents.facts.source")} testId="facts-source">
            <span title={zip.sha256}>{zip.sha256.slice(0, 19)}…</span>
            {source && (
              <span className="block font-sans text-ink-muted">
                {t("agents.contents.facts.sourceSize", { files: source.files.length, size: humanSize(source.size_bytes) })}
              </span>
            )}
          </Fact>
        )}
        {source?.dependencies && (
          <Fact label={t("agents.contents.facts.dependencies")} testId="facts-dependencies">
            {source.dependencies}
            {source.dependencies === "requirements.txt" && <Requirements org={org} slug={slug} version={version} />}
          </Fact>
        )}
        {hosted?.build && (
          <Fact label={t("agents.contents.facts.built")} testId="facts-built">
            {hosted.build.image ?? <span className="font-sans">{runStatusWord(hosted.build.status, t)}</span>}
          </Fact>
        )}
        {hosted && (
          <Fact label={t("agents.contents.facts.env")} testId="facts-env">
            {env.length === 0 ? (
              <span className="font-sans text-ink-muted">{t("agents.contents.facts.noEnv")}</span>
            ) : (
              <ul>
                {env.map((name) => (
                  <li key={name}>{name}</li>
                ))}
              </ul>
            )}
          </Fact>
        )}
        {importers && (
          <Fact label={t("agents.contents.facts.importedBy")} testId="facts-imported-by">
            {importers.length === 0 ? (
              <span className="font-sans text-ink-muted">{t("agents.contents.facts.importedByNone")}</span>
            ) : (
              <ul>
                {importers.map((path) => (
                  <li key={path}>{path}</li>
                ))}
              </ul>
            )}
            <span className="block font-sans text-ink-muted">{t("agents.contents.facts.importedByScope")}</span>
          </Fact>
        )}
      </dl>
    </aside>
  );
}
