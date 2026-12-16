// SPDX-License-Identifier: Apache-2.0
/** The keys the console reads a person's artifacts under: whoever changes one says which lists to read again. */

/** The key the artifact's head is read under: `latest` moves when a new version is written, and it is read again. */
export const artifactKey = (id: string, latest: number) => ["artifact", id, latest] as const;
/** Every read of one artifact's head starts with this one, whatever its latest version was. */
export const artifactHeadKey = (id: string) => ["artifact", id] as const;
/** Every list of the person's artifacts is read under a key that starts with this one. */
export const MY_ARTIFACTS_KEY = ["my-artifacts"] as const;
/** Who an artifact is shared with (S95-07): its owner's alone. */
export const artifactGrantsKey = (id: string) => ["artifact-grants", id] as const;
