// SPDX-License-Identifier: Apache-2.0
"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { OrgPageHeader } from "@/components/org-page-header";
import { Alert, Button, Card, Input, Textarea } from "@/components/ui";
import { api, ApiError } from "@/lib/api";
import { useSession } from "@/lib/session";
import type { AgentImportItem, AgentImportPreview } from "@/lib/types";

/**
 * Import an agent (ADR 0260, S91-27): from a repository URL or a pasted definition. The preview pins
 * a commit and writes nothing; "Create" names that commit and the preview's digest, so a source that
 * moved in between is refused (409) and nothing is created. Only a declarative agent is created here;
 * a plugin, hosted sources or a script skill are listed with the gate they keep.
 */
export default function ImportAgent() {
  const { org } = useSession();
  const router = useRouter();
  const [repo, setRepo] = useState("");
  const [ref, setRef] = useState("HEAD");
  const [path, setPath] = useState("");
  const [document, setDocument] = useState("");
  const [preview, setPreview] = useState<AgentImportPreview | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const source = () =>
    document.trim()
      ? { document }
      : { repo_url: repo.trim(), path: path.trim(), ref: ref.trim() || "HEAD" };

  async function read() {
    setError(null);
    setBusy(true);
    try {
      setPreview(await api.previewAgentImport(org, source()));
    } catch (e) {
      setPreview(null);
      setError(
        e instanceof ApiError ? e.message : "The source could not be read.",
      );
    } finally {
      setBusy(false);
    }
  }

  async function create(item: AgentImportItem) {
    if (!preview) return;
    setError(null);
    setBusy(true);
    try {
      const pinned = document.trim() ? { document } : { repo_url: repo.trim(), path: path.trim() };
      const agent = await api.applyAgentImport(org, {
        ...pinned,
        ...(preview.sha ? { sha: preview.sha } : {}),
        digest: preview.digest,
        item: item.path,
      });
      router.push(`/agents/${agent.slug}`);
    } catch (e) {
      setError(
        e instanceof ApiError && e.status === 409
          ? "The source changed since the preview. Read it again."
          : e instanceof ApiError
            ? e.message
            : "The agent could not be created.",
      );
    } finally {
      setBusy(false);
    }
  }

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
              {preview.repo
                ? `${preview.repo} at ${preview.sha?.slice(0, 12)}`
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
                    {item.applicable && (
                      <Button
                        tone="primary"
                        onClick={() => create(item)}
                        disabled={busy}
                      >
                        Create
                      </Button>
                    )}
                  </div>
                  {item.problem && (
                    <p className="mt-1 text-danger">{item.problem}</p>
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
                  {!item.applicable && !item.problem && (
                    <p className="mt-1 text-ink-muted">
                      Not created here: {item.why}
                    </p>
                  )}
                </li>
              ))}
            </ul>
          </div>
        </Card>
      )}
    </div>
  );
}
