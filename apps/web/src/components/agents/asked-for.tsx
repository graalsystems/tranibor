// SPDX-License-Identifier: Apache-2.0
"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { Alert, Badge, Button, Card, Empty, ReadState } from "@/components/ui";
import { ApiError, api } from "@/lib/api";
import { relative } from "@/lib/format";
import type { CapabilityAsked } from "@/lib/types";

/**
 * What the agent asked for while it ran (S91-24, ADR 0256 §5 and §7): one line per capability, however many
 * runs asked. A granted one can be added to the agent: that saves the next version, identical plus the one
 * line, and releases nothing. The reasons are text a model wrote: they are rendered as text, never as markup.
 */

const KIND: Record<CapabilityAsked["kind"], string> = {
  tool: "a tool",
  operation: "an operation",
  host: "a host",
  scope: "a path",
};

const STATUS: Record<CapabilityAsked["status"], { label: string; tone: "ok" | "danger" | "waiting" }> = {
  granted: { label: "granted", tone: "ok" },
  refused: { label: "refused", tone: "danger" },
  pending: { label: "waiting for an answer", tone: "waiting" },
};

export function sentence(item: Pick<CapabilityAsked, "kind" | "runs">): string {
  return `${item.runs === 1 ? "1 run" : `${item.runs} runs`} asked for ${KIND[item.kind]}`;
}

function Row({ org, slug, item, canPropose }: { org: string; slug: string; item: CapabilityAsked; canPropose: boolean }) {
  const client = useQueryClient();
  const pathname = usePathname();
  const add = useMutation({
    mutationFn: () => api.proposeAgentCapability(org, slug, { kind: item.kind, name: item.name }),
    onSuccess: async () => {
      await client.invalidateQueries({ queryKey: ["agent-capability-requests", org, slug] });
      await client.invalidateQueries({ queryKey: ["agent", org, slug] });
    },
  });
  const said = STATUS[item.status];
  const version = add.data?.version ?? item.proposed_version ?? null;
  return (
    <li className="space-y-1.5 py-3" data-testid="asked-row">
      <div className="flex flex-wrap items-baseline gap-x-2 gap-y-1">
        <code data-verbatim className="text-sm font-medium">
          {item.name}
        </code>
        <Badge tone={said.tone}>{said.label}</Badge>
        <span className="text-xs text-ink-muted">
          {sentence(item)}, last {relative(item.last_asked)}
        </span>
      </div>
      {item.reason && (
        <p className="text-sm text-ink-muted" data-testid="asked-reason">
          Its reason: <q>{item.reason}</q>
        </p>
      )}
      {item.status === "refused" && (
        <p className="text-sm" data-testid="asked-refused">
          Refused{item.decided_by ? ` by ${item.decided_by}` : ""}
          {item.refused_reason ? `: ${item.refused_reason}` : "."}
        </p>
      )}
      {item.status === "granted" && item.decided_by && <p className="text-xs text-ink-muted">Granted by {item.decided_by}, for the run.</p>}
      {(item.needs ?? []).map((need) => (
        <p key={`${need.kind}:${need.target}`} className="text-sm" data-testid="asked-needs">
          The version cannot carry this one:{" "}
          <Link className="underline" href={need.link}>
            {need.kind === "egress"
              ? need.state === "requested"
                ? "the egress request waits for an administrator"
                : "the organisation has not opened this host"
              : "the operation's policy is closed"}
          </Link>
          .
        </p>
      ))}
      {version != null ? (
        <p className="text-sm" data-testid="asked-proposed">
          Proposed as <Link className="underline" href={`${pathname}?tab=history&version=${version}`}>version {version}</Link>: saved, not released.
        </p>
      ) : item.can_propose && canPropose ? (
        <Button tone="primary" size="sm" onClick={() => add.mutate()} disabled={add.isPending}>
          Add it to the agent
        </Button>
      ) : null}
      {item.can_propose && !canPropose && version == null && (
        <p className="text-xs text-ink-muted">Adding it to the agent needs the right to publish it.</p>
      )}
      {add.error && (
        <Alert tone="danger">{add.error instanceof ApiError ? add.error.message : String(add.error)}</Alert>
      )}
    </li>
  );
}

export function AskedForCard({ org, slug, canPropose }: { org: string; slug: string; canPropose: boolean }) {
  const asked = useQuery({
    queryKey: ["agent-capability-requests", org, slug],
    queryFn: () => api.agentCapabilityRequests(org, slug),
    retry: false,
  });
  return (
    <Card title="What it asked for">
      <ReadState lecture={asked} quoi="what it asked for" />
      {asked.data &&
        (asked.data.items.length === 0 ? (
          <Empty>No run asked for anything it lacked.</Empty>
        ) : (
          <ul className="divide-y divide-line" data-testid="asked-list">
            {asked.data.items.map((item) => (
              <Row key={`${item.kind}:${item.name}`} org={org} slug={slug} item={item} canPropose={canPropose} />
            ))}
          </ul>
        ))}
    </Card>
  );
}
