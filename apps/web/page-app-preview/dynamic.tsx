// SPDX-License-Identifier: Apache-2.0
/** `next/dynamic` for the preview: the registry's components, in the one file, drawn as React's lazy ones. */
import { lazy, Suspense, type ComponentType } from "react";

export default function dynamic<P extends object>(load: () => Promise<ComponentType<P>>) {
  const Loaded = lazy(async () => ({ default: (await load()) as ComponentType<object> }));
  return function Dynamic(props: P) {
    return (
      <Suspense fallback={null}>
        <Loaded {...props} />
      </Suspense>
    );
  };
}
