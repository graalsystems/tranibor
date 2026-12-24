// SPDX-License-Identifier: Apache-2.0
"use client";

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { useEffect, useState, type ReactNode } from "react";
import { DocsProvider } from "@/components/docs-link";
import { EgressProvider } from "@/components/egress/egress-provider";
import { IS_MOCK, retryRead } from "@/lib/api";
import { confirmThisDevice } from "@/lib/push";
import { SessionProvider } from "@/lib/session";
import { ThemeProvider } from "@/lib/theme";
import { browserLabel } from "@/lib/user-agent";

/** Every load posts this browser's subscription again, when the person already allowed it (ADR 0194 §6): it keeps the device alive. */
function PushConfirmer() {
  useEffect(() => {
    if (!IS_MOCK) void confirmThisDevice(browserLabel(navigator.userAgent)).catch(() => undefined);
  }, []);
  return null;
}

export function Providers({ children }: { children: ReactNode }) {
  const [client] = useState(
    () =>
      new QueryClient({
        defaultOptions: {
          queries: { staleTime: 5_000, refetchOnWindowFocus: false, retry: retryRead },
        },
      }),
  );
  return (
    <ThemeProvider>
      <QueryClientProvider client={client}>
        <SessionProvider>
          <EgressProvider>
            <DocsProvider>{children}</DocsProvider>
            <PushConfirmer />
          </EgressProvider>
        </SessionProvider>
      </QueryClientProvider>
    </ThemeProvider>
  );
}
