// SPDX-License-Identifier: Apache-2.0
import { request } from "@/lib/api";

/** The Git identity a person declares for themselves (ADR TRANIBOR-3): `PUT /me/git-identity`, their own session only. */
export type GitIdentity = {
  git_name?: string | null;
  git_email?: string | null;
  git_identity_declared_at?: string | null;
};

/** Declare the identity, or clear it with two nulls. */
export function putMyGitIdentity(body: {
  git_name: string | null;
  git_email: string | null;
}): Promise<GitIdentity> {
  return request<GitIdentity>("/me/git-identity", {
    method: "PUT",
    body: JSON.stringify(body),
  });
}
