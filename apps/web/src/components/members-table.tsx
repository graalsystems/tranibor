// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useState } from "react";
import { Confirmation } from "@/components/confirmed-gesture";
import { InviteMemberForm } from "@/components/invite-member-form";
import {
  AdditiveRolesNote,
  PROJECT_ROLES,
  ROLE_LABEL_KEYS,
  ROLES,
  peopleOf,
  rank,
  type Role,
} from "@/components/members";
import {
  Button,
  Card,
  Empty,
  ErrorNote,
  ReadState,
  Select,
  Table,
  TBody,
  TD,
  TH,
  THead,
  TR,
} from "@/components/ui";
import { api } from "@/lib/api";
import { useMessages } from "@/lib/i18n";
import { useMemberPages } from "@/lib/member-pages";
import { useSession } from "@/lib/session";

/**
 * The members of a scope (S30-06, plan item 9): the organisation — one row per person, their
 * organisation role and the projects they belong to — or one project — its members and their
 * project role. The roles offered are those of the scope: no `org_admin` on a project row. A role
 * chosen in a list applies once confirmed (S23-07).
 */
export function MembersTable({ project }: { project?: string }) {
  const { org, me } = useSession();
  const { t } = useMessages();
  const label = (role: Role) => t(ROLE_LABEL_KEYS[role]);
  const client = useQueryClient();
  const members = useMemberPages(org, { project });
  const roles: readonly Role[] = project ? PROJECT_ROLES : ROLES;
  const [toRemove, setToRemove] = useState<string | null>(null);
  const [newRole, setNewRole] = useState<{ key: string; role: Role } | null>(
    null,
  );
  const [message, setMessage] = useState<string | null>(null);
  const self = (email: string) => Boolean(me?.email && email === me.email);

  async function refresh() {
    await client.invalidateQueries({ queryKey: ["members", org] });
  }
  async function act(gesture: () => Promise<unknown>, done: string) {
    setMessage(null);
    try {
      await gesture();
      setMessage(done);
      await refresh();
    } catch (cause) {
      setMessage(
        cause instanceof Error
          ? cause.message
          : t("partsB.membersTable.refused"),
      );
    }
  }

  const people = peopleOf(members.rows).map((person) => ({
    ...person,
    // On a project's page, the role shown is the project's.
    role: project
      ? (person.projects.find((p) => p.slug === project)?.role ?? null)
      : person.orgRole,
  }));

  return (
    <Card
      title={
        project
          ? t("partsB.membersTable.titleProject")
          : t("partsB.membersTable.titleOrg", { org })
      }
    >
      <div className="space-y-4">
        <AdditiveRolesNote />
        <InviteMemberForm
          org={org}
          project={project}
          onInvited={async (_, said) => {
            setMessage(said);
            await refresh();
          }}
          onRefused={setMessage}
        />
        {message && (
          <p className="text-sm" role="status">
            {message}
          </p>
        )}
        {members.error ? (
          <ErrorNote>{String(members.error)}</ErrorNote>
        ) : !members.data ? (
          <ReadState
            lecture={members}
            quoi={t("partsB.membersTable.readWhat")}
          />
        ) : people.length === 0 ? (
          <Empty>{t("partsB.membersTable.empty")}</Empty>
        ) : (
          <Table
            aria-label={
              project
                ? t("partsB.membersTable.titleProject")
                : t("partsB.membersTable.titleOrg", { org })
            }
            data-testid="members"
          >
            <THead>
              <TR>
                <TH>{t("partsB.membersTable.col.member")}</TH>
                <TH>
                  {project
                    ? t("partsB.membersTable.col.projectRole")
                    : t("partsB.membersTable.col.orgRole")}
                </TH>
                {!project && <TH>{t("partsB.membersTable.col.projects")}</TH>}
                <TH>
                  <span className="sr-only">
                    {t("partsB.membersTable.col.actions")}
                  </span>
                </TH>
              </TR>
            </THead>
            <TBody>
              {people.map((person) => {
                const key = person.userId || person.email;
                const shown = newRole?.key === key ? newRole.role : person.role;
                const lowering =
                  person.role != null &&
                  newRole?.key === key &&
                  rank(newRole.role) < rank(person.role);
                return (
                  <TR key={key} data-testid={`member-${person.email}`}>
                    <TD>
                      {person.userId ? (
                        <Link
                          href={`/admin/members/${encodeURIComponent(person.userId)}`}
                          data-verbatim
                        >
                          {person.email}
                        </Link>
                      ) : (
                        person.email
                      )}
                    </TD>
                    <TD>
                      <Select
                        aria-label={
                          project
                            ? t("partsB.membersTable.roleOfOn", {
                                email: person.email,
                                project,
                              })
                            : t("partsB.membersTable.roleOf", {
                                email: person.email,
                              })
                        }
                        value={shown ?? ""}
                        onChange={(event) => {
                          const role = event.target.value as Role;
                          setNewRole(
                            role === person.role ? null : { key, role },
                          );
                        }}
                        className="w-auto"
                      >
                        {shown == null && (
                          <option value="">
                            {t("partsB.membersTable.projectRolesOnly")}
                          </option>
                        )}
                        {roles.map((role) => (
                          <option key={role} value={role}>
                            {label(role)}
                          </option>
                        ))}
                      </Select>
                      {newRole?.key === key && (
                        <div className="mt-2 max-w-sm">
                          <Confirmation
                            ton={
                              self(person.email) && lowering
                                ? "danger"
                                : "primary"
                            }
                            question={
                              self(person.email) && lowering
                                ? t("partsB.membersTable.lowerSelf", {
                                    role: label(newRole.role),
                                    current: label(person.role!),
                                  })
                                : project
                                  ? t("partsB.membersTable.makeOn", {
                                      email: person.email,
                                      role: label(newRole.role),
                                      project,
                                    })
                                  : t("partsB.membersTable.make", {
                                      email: person.email,
                                      role: label(newRole.role),
                                    })
                            }
                            confirmer={
                              self(person.email)
                                ? t("partsB.membersTable.confirmMe", {
                                    role: label(newRole.role),
                                  })
                                : t("partsB.membersTable.confirm", {
                                    email: person.email,
                                    role: label(newRole.role),
                                  })
                            }
                            action={async () => {
                              await api.addMember(org, {
                                email: person.email,
                                role: newRole.role,
                                project_slug: project ?? null,
                              });
                              setMessage(
                                t("partsB.membersTable.isNow", {
                                  email: person.email,
                                  role: label(newRole.role),
                                }),
                              );
                              await refresh();
                            }}
                            onDone={() => setNewRole(null)}
                            onAnnuler={() => setNewRole(null)}
                          />
                        </div>
                      )}
                    </TD>
                    {!project && (
                      <TD
                        className="text-xs text-ink-muted"
                        title={person.projects
                          .map((p) => `${p.slug}: ${label(p.role)}`)
                          .join(", ")}
                      >
                        {person.projects.length === 0
                          ? "—"
                          : person.projects.map((p) => (
                              <span key={p.slug} className="mr-2 inline-block">
                                <span data-verbatim className="font-mono">
                                  {p.slug}
                                </span>{" "}
                                · {label(p.role)}
                              </span>
                            ))}
                      </TD>
                    )}
                    <TD>
                      {person.role == null ? null : toRemove === key ? (
                        <span className="inline-flex gap-2">
                          <Button
                            size="sm"
                            tone="danger"
                            onClick={() =>
                              void act(
                                () =>
                                  api.removeMember(
                                    org,
                                    person.userId,
                                    project ?? null,
                                  ),
                                project
                                  ? t("partsB.membersTable.removedFrom", {
                                      email: person.email,
                                      project,
                                    })
                                  : t("partsB.membersTable.removed", {
                                      email: person.email,
                                    }),
                              ).then(() => setToRemove(null))
                            }
                          >
                            {t("partsB.membersTable.confirmRemoval")}
                          </Button>
                          <Button size="sm" onClick={() => setToRemove(null)}>
                            {t("partsB.membersTable.cancel")}
                          </Button>
                        </span>
                      ) : (
                        <Button size="sm" onClick={() => setToRemove(key)}>
                          {t("partsB.membersTable.remove")}
                          <span className="sr-only"> {person.email}</span>
                        </Button>
                      )}
                    </TD>
                  </TR>
                );
              })}
            </TBody>
          </Table>
        )}
        {members.hasMore && (
          <div>
            <Button
              size="sm"
              onClick={() => void members.fetchNextPage()}
              disabled={members.isFetchingNextPage}
            >
              {t("partsB.membersTable.more")}
            </Button>
          </div>
        )}
      </div>
    </Card>
  );
}
