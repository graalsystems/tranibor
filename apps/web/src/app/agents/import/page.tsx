// SPDX-License-Identifier: Apache-2.0
"use client";

import Link from "next/link";
import { useState } from "react";
import { OrgPageHeader } from "@/components/org-page-header";
import { Alert, Button, Card, Input, Textarea } from "@/components/ui";
import { api, ApiError } from "@/lib/api";
import { useSession } from "@/lib/session";
import type {
  AgentImportOutcome,
  AgentImportPreview,
  AgentImportResult,
} from "@/lib/types";

/**
 * Import (ADR 0260, S91-27): from a repository URL or a pasted definition. The preview pins a commit and
 * writes nothing; "Apply" names that commit and the preview's digest, so a source that moved in
 * between is refused (409) and nothing is created. Each ticked item goes through its own gate, and the
 * answer says, item by item, what was created, what waits for whom and what was refused.
 * a plugin, hosted sources or a script skill are listed with the gate they keep.
 */
const OUTCOME_LABEL: Record<string, string> = {
  creates: "Will be created",
  waits: "Will wait for a second person",
  listed: "Listed only",
};

export default function ImportAgent() {
  const { org } = useSession();
  const [repo, setRepo] = useState("");
  const [ref, setRef] = useState("HEAD");
  const [path, setPath] = useState("");
  const [document, setDocument] = useState("");
  const [preview, setPreview] = useState<AgentImportPreview | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [chosen, setChosen] = useState<string[]>([]);
  const [result, setResult] = useState<AgentImportResult | null>(null);

  const source = () =>
    document.trim()
      ? { document }
      : { url: repo.trim(), path: path.trim(), ref: ref.trim() || "HEAD" };

  async function read() {
    setError(null);
    setBusy(true);
    try {
      const read = await api.previewAgentImport(org, source());
      setPreview(read);
      setResult(null);
      setChosen(
        read.items
          .filter((i) => i.outcome && i.outcome !== "listed")
          .map((i) => i.path),
      );
    } catch (e) {
      setPreview(null);
      setError(
        e instanceof ApiError ? e.message : "The source could not be read.",
      );
    } finally {
      setBusy(false);
    }
  }

  async function apply() {
    if (!preview || chosen.length === 0) return;
    setError(null);
    setBusy(true);
    try {
      const pinned = document.trim()
        ? { document }
        : { url: repo.trim(), path: path.trim() };
      setResult(
        await api.applyAgentImportItems(org, {
          ...pinned,
          ...(preview.sha ? { sha: preview.sha } : {}),
          digest: preview.digest,
          items: chosen,
        }),
      );
    } catch (e) {
      setError(
        e instanceof ApiError && e.status === 409
          ? "The source changed since the preview. Read it again."
          : e instanceof ApiError
            ? e.message
            : "The items could not be applied.",
      );
    } finally {
      setBusy(false);
    }
  }

  const toggle = (path: string) =>
    setChosen((now) =>
      now.includes(path) ? now.filter((p) => p !== path) : [...now, path],
    );

  return (
    <div className="space-y-4">
      <OrgPageHeader
        title="Import an agent"
        description="From a github.com or gitlab.com repository, or a pasted definition. You see what it holds before anything is written."
        actions={<Link href="/agents">Back to agents</Link>}
      />
      <Card>
        <div className="space-y-3 p-4">
          <label className="block text-sm">
            Repository URL
            <Input
              value={repo}
              onChange={(e) => setRepo(e.target.value)}
              placeholder="https://github.com/acme/agents"
            />
          </label>
          <div className="grid gap-3 sm:grid-cols-2">
            <label className="block text-sm">
              Branch, tag or commit
              <Input value={ref} onChange={(e) => setRef(e.target.value)} />
            </label>
            <label className="block text-sm">
              Folder
              <Input value={path} onChange={(e) => setPath(e.target.value)} />
            </label>
          </div>
          <label className="block text-sm">
            Or paste a definition (YAML or JSON)
            <Textarea
              rows={6}
              value={document}
              onChange={(e) => setDocument(e.target.value)}
            />
          </label>
          <Button
            onClick={read}
            disabled={busy || (!repo.trim() && !document.trim())}
          >
            Read
          </Button>
        </div>
      </Card>
      {error && <Alert tone="danger" title={error} />}
      {preview && (
        <Card>
          <div className="space-y-3 p-4">
            <p className="text-sm text-ink-muted">
              {preview.url
                ? `${preview.url} at ${preview.sha?.slice(0, 12)}`
                : "The pasted definition"}
            </p>
            {preview.items.length === 0 && (
              <p className="text-sm">Nothing importable was found.</p>
            )}
            <ul className="space-y-3">
              {preview.items.map((item) => (
                <li key={item.path} className="rounded-md border p-3 text-sm">
                  <div className="flex items-center justify-between gap-3">
                    <span>
                      <strong>{item.name ?? item.path}</strong> ·{" "}
                      {item.shape.replaceAll("_", " ")} · {item.path}
                    </span>
                    {item.outcome && item.outcome !== "listed" ? (
                      <label className="flex items-center gap-2 whitespace-nowrap">
                        <input
                          type="checkbox"
                          checked={chosen.includes(item.path)}
                          onChange={() => toggle(item.path)}
                          aria-label={`Apply ${item.name ?? item.path}`}
                        />
                        {OUTCOME_LABEL[item.outcome]}
                      </label>
                    ) : (
                      <span className="text-ink-muted">
                        {OUTCOME_LABEL.listed}
                      </span>
                    )}
                  </div>
                  {item.problem && (
                    <p className="mt-1 text-danger-text">{item.problem}</p>
                  )}
                  {(item.notes ?? []).map((note) => (
                    <p key={note} className="mt-1 text-ink-muted">
                      {note}
                    </p>
                  ))}
                  {(item.ignored ?? []).length > 0 && (
                    <p className="mt-1 text-ink-muted">
                      Computed by the platform, not read:{" "}
                      {(item.ignored ?? []).join(", ")}
                    </p>
                  )}
                  {item.outcome === "listed" && !item.problem && (
                    <p className="mt-1 text-ink-muted">
                      Not created here: {item.why}
                    </p>
                  )}
                </li>
              ))}
            </ul>
            <Button
              tone="primary"
              onClick={apply}
              disabled={busy || chosen.length === 0}
            >
              Apply {chosen.length} {chosen.length === 1 ? "item" : "items"}
            </Button>
          </div>
        </Card>
      )}
      {result && <ImportResult result={result} />}
    </div>
  );
}

function Group({
  title,
  tone,
  rows,
}: {
  title: string;
  tone: string;
  rows: AgentImportOutcome[];
}) {
  if (rows.length === 0) return null;
  return (
    <section aria-label={title} className="space-y-2">
      <h3 className={`text-sm font-semibold ${tone}`}>
        {title} ({rows.length})
      </h3>
      <ul className="space-y-2">
        {rows.map((row) => (
          <li key={row.path} className="rounded-md border p-3 text-sm">
            <strong>{row.ref ?? row.path}</strong> ·{" "}
            {row.shape.replaceAll("_", " ")} · {row.path}
            <p className="mt-1 text-ink-muted">{row.detail}</p>
            {row.waits_for && (
              <p className="mt-1">
                Waits for: {row.waits_for}
                {row.shape === "plugin" && row.request && (
                  <>
                    {" "}
                    <Link className="underline" href="/library/plugins">
                      Plugin approvals
                    </Link>
                  </>
                )}
              </p>
            )}
            {!row.waits_for &&
              row.ref &&
              (row.shape === "declarative_agent" ||
                row.shape === "a2a_card" ||
                row.shape === "hosted_sources") && (
                <Link className="underline" href={`/agents/${row.ref}`}>
                  Open the agent
                </Link>
              )}
          </li>
        ))}
      </ul>
    </section>
  );
}

function ImportResult({ result }: { result: AgentImportResult }) {
  return (
    <Card>
      <div className="space-y-4 p-4">
        <Group title="Created" tone="text-ok" rows={result.created ?? []} />
        <Group
          title="Waiting for a person"
          tone="text-warn"
          rows={result.waiting ?? []}
        />
        <Group title="Refused" tone="text-danger-text" rows={result.refused ?? []} />
      </div>
    </Card>
  );
}
