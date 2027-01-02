// SPDX-License-Identifier: Apache-2.0
/** `next/link` for the preview: a link that changes the address without loading the page again. */
import type { AnchorHTMLAttributes, MouseEvent } from "react";
import { go } from "./navigation";

export default function Link({
  href,
  onClick,
  children,
  ...rest
}: AnchorHTMLAttributes<HTMLAnchorElement> & { href: string }) {
  const follow = (event: MouseEvent<HTMLAnchorElement>) => {
    onClick?.(event);
    if (event.defaultPrevented || event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey) return;
    event.preventDefault();
    go(href);
  };
  return (
    <a href={href} onClick={follow} {...rest}>
      {children}
    </a>
  );
}
