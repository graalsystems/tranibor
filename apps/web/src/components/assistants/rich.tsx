// SPDX-License-Identifier: Apache-2.0
import { Fragment, type ReactNode } from "react";

/**
 * A translated message with React nodes in it (ADR 0241): each `{name}` placeholder `t` left in place is
 * replaced by `nodes[name]`, so that a sentence keeps its own word order in each language around a link,
 * a code or a strong word.
 */
export function rich(
  message: string,
  nodes: Record<string, ReactNode>,
): ReactNode {
  return message
    .split(/\{(\w+)\}/g)
    .map((part, index) =>
      index % 2 === 0 ? (
        part
      ) : (
        <Fragment key={index}>
          {part in nodes ? nodes[part] : `{${part}}`}
        </Fragment>
      ),
    );
}
