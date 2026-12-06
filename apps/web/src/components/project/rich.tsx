// SPDX-License-Identifier: Apache-2.0
import { Fragment, type ReactNode } from "react";

/**
 * A translated sentence with elements inside it (ADR 0241): each `{name}` of the message is replaced by
 * `parts[name]`, so that a link or a code stays where the language puts it. A name with no part is
 * left as written.
 */
export function rich(
  message: string,
  parts: Record<string, ReactNode>,
): ReactNode {
  return message
    .split(/\{(\w+)\}/g)
    .map((piece, index) =>
      index % 2 === 1 ? (
        <Fragment key={index}>
          {piece in parts ? parts[piece] : `{${piece}}`}
        </Fragment>
      ) : (
        piece
      ),
    );
}
