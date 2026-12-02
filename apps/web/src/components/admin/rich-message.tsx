// SPDX-License-Identifier: Apache-2.0
import { Fragment, type ReactNode } from "react";

/**
 * A translated sentence with elements inside it (ADR 0241): each `{name}` of `message` left unfilled by
 * `t` is replaced by `parts[name]`, so a `<code>` or a link sits where each language puts it.
 */
export function richMessage(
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
