// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQueries, useQuery } from "@tanstack/react-query";
import { Download, X } from "lucide-react";
import { useRouter } from "next/navigation";
import { useRef, useState } from "react";
import { CopyButton, IconAction } from "@/components/ask/message-actions";
import { a2aOf } from "@/components/remote/remote-definition";
import { CodeViewer } from "@/components/code-viewer";
import { Badge, Card, Field, Select } from "@/components/ui";
import {
  agentFiles,
  defaultFile,
  languageOf,
  zipDigest,
  type AgentFile,
  type AgentFileNote,
  type CodeLanguage,
  type SkillListing,
} from "@/lib/agent-files";
import { currentVersion, sortedVersions, versionOf } from "@/lib/agent-versions";
import { ApiError, api } from "@/lib/api";
import { humanSize } from "@/lib/artifacts";
import { useMessages } from "@/lib/i18n";
import type { Agent, AgentSpec } from "@/lib/types";
import { AgentFacts } from "./agent-facts";
import { AgentFileTree } from "./agent-file-tree";
import { QuickOpen } from "./quick-open";

/**
 * The Contents tab of an agent (S90-24, reworking S90-23): one version's raw content as files, read as in an
 * editor. A tree on the left (`agent.yaml`, `instructions.md`, a hosted zip's `source/`, each bound skill's
 * `skills/<slug>/`, a remote agent's `card.json`); the file on the right, read-only, with line numbers and
 * its language's colours, a copy and a download. The version and the file are in the address
 * (`&version=N&file=<path>`). Never what a run was sent: no prompt is stored (ADR 0015, ADR 0141 §5).
 */

const LANGUAGE_NAMES: Record<Exclude<CodeLanguage, "text">, string> = {
  python: "Python",
  yaml: "YAML",
  markdown: "Markdown",
  json: "JSON",
  javascript: "JavaScript",
  typescript: "TypeScript",
  toml: "TOML",
  shell: "Shell",
  dockerfile: "Dockerfile",
};

function reasonOf(error: unknown): string {
  if (error instanceof ApiError)
    return error.status === 404 || error.status === 403 ? `HTTP ${error.status}` : error.message;
  return String(error);
}

/** One file of a zip version, read once and shared by its tab, its viewer and the "imported by" fact. */
const sourceKey = (org: string, slug: string, version: number, path: string) =>
  ["agent-source-file", org, slug, version, path] as const;

function contentsHref(slug: string, version: number | null, file: string | null): string {
  const query = new URLSearchParams({ tab: "contents" });
  if (version !== null) query.set("version", String(version));
  if (file !== null) query.set("file", file);
  return `/agents/${slug}?${query.toString()}`;
}

/** The files of each skill the version binds, at the version it pins, else at the skill's current one. */
function useSkillListings(org: string, spec: AgentSpec): { listings: SkillListing[]; loading: boolean } {
  const skills = spec.skills ?? [];
  const metas = useQueries({
    queries: skills.map((s) => ({
      queryKey: ["skill", org, s.slug],
      queryFn: () => api.skill(org, s.slug),
      enabled: s.version == null,
      retry: false,
    })),
  });
  const numbers = skills.map((s, n) => s.version ?? metas[n]?.data?.latest_version ?? null);
  const versions = useQueries({
    queries: skills.map((s, n) => ({
      queryKey: ["skill-version", org, s.slug, numbers[n]],
      queryFn: () => api.skillVersion(org, s.slug, numbers[n] ?? 1),
      enabled: numbers[n] !== null,
      retry: false,
    })),
  });
  const listings: SkillListing[] = [];
  let loading = false;
  skills.forEach((s, n) => {
    const error = metas[n]?.error ?? versions[n]?.error;
    const files = versions[n]?.data?.files;
    if (error) listings.push({ slug: s.slug, error: reasonOf(error) });
    else if (versions[n]?.data) listings.push({ slug: s.slug, files: files ?? {} });
    else loading = true;
  });
  return { listings, loading };
}

function Message({ children, testId }: { children: string; testId: string }) {
  return (
    <p className="p-4 text-sm text-ink-muted" data-testid={testId}>
      {children}
    </p>
  );
}

function noteText(note: AgentFileNote, t: ReturnType<typeof useMessages>["t"]): string {
  switch (note.kind) {
    case "image":
      return t("agents.contents.imageNote", { image: note.image });
    case "code":
      return t("agents.contents.codeNote", { image: note.image, command: note.command });
    case "sourceUnreadable":
      return t("agents.contents.sourceUnreadable", { reason: note.reason });
    case "skillUnreadable":
      return t("agents.contents.skillUnreadable", { reason: note.reason });
  }
}

/** The file's text with its actions and its status line, or the sentence that stands for it. */
function Opened({ path, text, size, version }: { path: string; text: string; size?: number; version: number }) {
  const { t } = useMessages();
  const language = languageOf(path);
  const lines = text === "" ? 0 : text.split("\n").length - (text.endsWith("\n") ? 1 : 0);
  const bytes = size ?? new TextEncoder().encode(text).length;
  function download() {
    const link = window.document.createElement("a");
    link.href = URL.createObjectURL(new Blob([text], { type: "text/plain;charset=utf-8" }));
    link.download = path.slice(path.lastIndexOf("/") + 1);
    link.click();
    URL.revokeObjectURL(link.href);
  }
  return (
    <div className="flex h-full min-h-0 flex-col">
      <div className="flex items-center justify-between gap-2 border-b border-line px-3 py-1.5">
        <span className="break-all font-mono text-xs text-ink" data-testid="contents-path">
          {path}
        </span>
        <span className="flex shrink-0 items-center gap-1">
          <CopyButton text={text} label={t("agents.contents.copyFile")} />
          <IconAction label={t("agents.contents.download")} onClick={download}>
            <Download aria-hidden className="size-4" />
          </IconAction>
        </span>
      </div>
      <div className="min-h-0 flex-1">
        <CodeViewer key={path} value={text} language={language} label={path} />
      </div>
      <p
        className="flex flex-wrap gap-x-3 border-t border-line bg-surface-muted px-3 py-1 text-xs text-ink-muted"
        data-testid="contents-status"
      >
        <span>{language === "text" ? t("agents.contents.plainText") : LANGUAGE_NAMES[language]}</span>
        <span>
          {lines === 1 ? t("agents.definition.linesOne") : t("agents.definition.linesMany", { count: lines })}
        </span>
        <span>{humanSize(bytes)}</span>
        <span>v{version}</span>
      </p>
    </div>
  );
}

/** A file of the hosted zip, read when it is opened. */
function SourceFile({
  org,
  slug,
  version,
  file,
}: {
  org: string;
  slug: string;
  version: number;
  file: Extract<AgentFile, { kind: "source" }>;
}) {
  const { t } = useMessages();
  const read = useQuery({
    queryKey: sourceKey(org, slug, version, file.sourcePath),
    queryFn: () => api.agentSourceFile(org, slug, version, file.sourcePath),
    retry: false,
    staleTime: Infinity,
  });
  if (read.error)
    return (
      <Message testId="contents-file-unreadable">
        {t("agents.contents.fileUnreadable", { reason: reasonOf(read.error) })}
      </Message>
    );
  if (!read.data) return <Message testId="contents-reading">{t("agents.contents.reading")}</Message>;
  if (read.data.unreadable === "too_large")
    return (
      <Message testId="contents-too-large">
        {t("agents.contents.tooLarge", { size: humanSize(read.data.size_bytes) })}
      </Message>
    );
  if (read.data.unreadable === "binary" || read.data.text == null)
    return (
      <Message testId="contents-binary">
        {t("agents.contents.binary", { size: humanSize(read.data.size_bytes) })}
      </Message>
    );
  return <Opened path={file.path} text={read.data.text} size={read.data.size_bytes} version={version} />;
}

function FilePane({
  org,
  slug,
  version,
  file,
  loading,
}: {
  org: string;
  slug: string;
  version: number;
  file: AgentFile | undefined;
  loading: boolean;
}) {
  const { t } = useMessages();
  if (!file)
    return <Message testId="contents-reading">{t(loading ? "agents.contents.reading" : "agents.contents.noFile")}</Message>;
  switch (file.kind) {
    case "text":
      return <Opened path={file.path} text={file.text} version={version} />;
    case "source":
      return <SourceFile org={org} slug={slug} version={version} file={file} />;
    case "binary":
      return <Message testId="contents-binary">{t("agents.contents.binary", { size: file.label })}</Message>;
    case "note":
      return <Message testId={`contents-note-${file.note.kind}`}>{noteText(file.note, t)}</Message>;
  }
}

/**
 * The tree, the open files' tabs, the file shown and the "What it is" pane of one version. Keyed by the version:
 * another version starts with no tab open. Ctrl+P (Cmd+P) opens the quick-open while the focus is inside it,
 * never for the rest of the console.
 */
function Explorer({
  org,
  agent,
  version,
  spec,
  remote,
  file,
  asked,
}: {
  org: string;
  agent: Agent;
  version: number;
  spec: AgentSpec;
  remote: boolean;
  file: string | null;
  asked: number | null;
}) {
  const { t } = useMessages();
  const router = useRouter();
  const sha256 = remote ? null : zipDigest(spec);
  const source = useQuery({
    queryKey: ["hosted-source", org, sha256],
    queryFn: () => api.hostedSource(org, sha256 ?? ""),
    enabled: sha256 !== null,
    retry: false,
    staleTime: Infinity,
  });
  const skills = useSkillListings(org, remote ? {} : spec);
  const files = agentFiles({
    spec,
    remote,
    source: source.error ? { error: reasonOf(source.error) } : { files: source.data?.files },
    skills: skills.listings,
  });
  const loading = (sha256 !== null && source.isPending) || skills.loading;
  const byPath = new Map(files.map((f) => [f.path, f]));
  // The address names a file not read yet (its zip, its skill): it is waited for, not replaced.
  const selected = file !== null && (byPath.has(file) || loading) ? file : defaultFile(spec, files);
  const [opened, setOpened] = useState<string[]>([]);
  const tabs = opened.includes(selected) ? opened : [...opened, selected];
  const [quickOpen, setQuickOpen] = useState(false);
  const returnFocus = useRef<HTMLElement | null>(null);
  const show = (path: string) => {
    setOpened(tabs.includes(path) ? tabs : [...tabs, path]);
    router.replace(contentsHref(agent.slug, asked, path));
  };
  const close = (path: string) => {
    const at = tabs.indexOf(path);
    const rest = tabs.filter((p) => p !== path);
    setOpened(rest);
    if (path === selected) {
      const next = rest[at] ?? rest[at - 1] ?? defaultFile(spec, files);
      router.replace(contentsHref(agent.slug, asked, next));
    }
  };
  // The texts of the zip's Python files open in a tab, from the queries that read them: "imported by".
  const pythonTabs = tabs.flatMap((path) => {
    const entry = byPath.get(path);
    return entry?.kind === "source" && entry.sourcePath.endsWith(".py") ? [entry.sourcePath] : [];
  });
  const texts = useQueries({
    queries: pythonTabs.map((path) => ({
      queryKey: sourceKey(org, agent.slug, version, path),
      queryFn: () => api.agentSourceFile(org, agent.slug, version, path),
      retry: false,
      staleTime: Infinity,
    })),
  });
  const openTexts = new Map<string, string>();
  pythonTabs.forEach((path, n) => {
    const text = texts[n]?.data?.text;
    if (text) openTexts.set(path, text);
  });
  const openQuick = () => {
    returnFocus.current = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    setQuickOpen(true);
  };
  const closeQuick = () => {
    setQuickOpen(false);
    returnFocus.current?.focus();
  };
  const label = t("agents.contents.files", { version });
  return (
    // The quick-open's shortcut is heard here, where the focus is in the explorer, and nowhere else in the console:
    // the keys go to the tree, the tabs and the viewer, which are interactive themselves.
    // eslint-disable-next-line jsx-a11y/no-static-element-interactions
    <div
      className="relative flex min-h-[32rem] flex-col overflow-hidden rounded border border-line bg-surface md:flex-row"
      data-testid="contents-explorer"
      onKeyDown={(event) => {
        if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "p") {
          event.preventDefault();
          openQuick();
        }
      }}
    >
      {quickOpen && (
        <QuickOpen
          paths={files.map((f) => f.path)}
          onPick={(path) => {
            setQuickOpen(false);
            show(path);
          }}
          onClose={closeQuick}
        />
      )}
      <nav
        aria-label={label}
        className="max-h-[70vh] shrink-0 overflow-auto border-b border-line bg-surface-muted md:w-64 md:border-b-0 md:border-r"
      >
        <div className="flex items-center justify-between gap-2 border-b border-line px-2 py-1">
          <span className="text-xs font-semibold text-ink">{t("agents.contents.explorer")}</span>
          <button
            type="button"
            className="rounded px-1.5 py-0.5 text-xs text-ink-muted hover:bg-surface hover:text-ink focus-visible:ring-2 focus-visible:ring-focus"
            onClick={openQuick}
            aria-keyshortcuts="Control+P Meta+P"
          >
            {t("agents.contents.goToFile")} <kbd className="font-mono">Ctrl+P</kbd>
          </button>
        </div>
        <AgentFileTree
          paths={files.map((f) => f.path)}
          notes={new Set(files.filter((f) => f.kind === "note").map((f) => f.path))}
          selected={selected}
          onSelect={show}
          label={label}
        />
        {loading && (
          <p className="px-3 py-1 text-xs text-ink-muted" data-testid="contents-tree-loading">
            {t("agents.contents.readingTree")}
          </p>
        )}
      </nav>
      <section className="flex h-[70vh] min-w-0 flex-1 flex-col" aria-label={selected}>
        <nav aria-label={t("agents.contents.openFiles")} className="flex overflow-x-auto border-b border-line bg-surface-muted" data-testid="contents-tabs">
          {tabs.map((path) => (
            <span
              key={path}
              className={`flex shrink-0 items-center border-r border-line text-xs ${path === selected ? "bg-surface text-ink" : "text-ink-muted"}`}
            >
              <button
                type="button"
                aria-current={path === selected ? "page" : undefined}
                title={path}
                className="px-2 py-1 font-mono hover:text-ink focus-visible:ring-2 focus-visible:ring-focus"
                onClick={() => show(path)}
              >
                {path.slice(path.lastIndexOf("/") + 1)}
              </button>
              <button
                type="button"
                aria-label={t("agents.contents.closeTab", { name: path })}
                className="px-1 py-1 hover:text-ink focus-visible:ring-2 focus-visible:ring-focus"
                onClick={() => close(path)}
              >
                <X aria-hidden className="size-3" />
              </button>
            </span>
          ))}
        </nav>
        <div className="min-h-0 flex-1">
          <FilePane org={org} slug={agent.slug} version={version} file={byPath.get(selected)} loading={loading} />
        </div>
      </section>
      <AgentFacts
        org={org}
        slug={agent.slug}
        version={version}
        spec={spec}
        remote={remote}
        source={source.data}
        selected={selected}
        openTexts={openTexts}
      />
    </div>
  );
}

export function AgentContents({
  org,
  agent,
  version,
  file,
}: {
  org: string;
  agent: Agent;
  version: number | null;
  file: string | null;
}) {
  const { t } = useMessages();
  const router = useRouter();
  const current = currentVersion(agent);
  const shown =
    (version != null ? versionOf(agent, version) : undefined) ??
    versionOf(agent, current) ??
    sortedVersions(agent)[0];
  if (!shown) return <p className="text-sm text-ink-muted">{t("agents.history.noVersion")}</p>;
  const spec: AgentSpec = shown.spec ?? {};
  const remote = agent.kind === "remote" && a2aOf(spec) !== undefined;
  const asked = version != null && shown.version === version ? version : null;
  return (
    <div className="space-y-4" data-testid="agent-contents">
      <Card>
        <div className="flex flex-wrap items-end justify-between gap-3">
          <div className="space-y-1">
            <p className="flex flex-wrap items-baseline gap-2">
              <span className="font-mono text-lg font-semibold">v{shown.version}</span>
              {shown.version === current ? (
                <Badge tone="ok">{t("agents.history.current")}</Badge>
              ) : (
                <Badge tone="neutral">{t("agents.definition.older")}</Badge>
              )}
            </p>
            <p className="max-w-3xl text-sm text-ink-muted" data-testid="contents-intro">
              {t("agents.contents.intro")}
            </p>
          </div>
          {sortedVersions(agent).length > 1 && (
            <Field label={t("agents.definition.version")}>
              {(props) => (
                <Select
                  {...props}
                  value={shown.version}
                  onChange={(e) => {
                    const n = Number(e.target.value);
                    router.push(contentsHref(agent.slug, n === current ? null : n, null));
                  }}
                >
                  {sortedVersions(agent).map((v) => (
                    <option key={v.version} value={v.version}>
                      {`v${v.version}${v.version === current ? ` — ${t("agents.history.current")}` : ""}`}
                    </option>
                  ))}
                </Select>
              )}
            </Field>
          )}
        </div>
      </Card>
      <Explorer
        key={shown.version}
        org={org}
        agent={agent}
        version={shown.version}
        spec={spec}
        remote={remote}
        file={file}
        asked={asked}
      />
    </div>
  );
}
