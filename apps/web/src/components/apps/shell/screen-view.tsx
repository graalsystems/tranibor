// SPDX-License-Identifier: Apache-2.0
"use client";

/**
 * One screen: its blocks, which `BlockView` draws by their type, or the partner's own page. A screen
 * already read is shown at once when one comes back to it, then read again.
 */
import { useEffect, useState } from "react";
import type { AppScreen, MyApp } from "@tranibor/contracts/api";
import { AppPage, BlockView } from "@/components/apps/registry";
import { ApiError } from "@/lib/api";
import { appApi } from "@/lib/apps/api";
import { useAppMessages } from "@/lib/apps/i18n";
import { useAppSession } from "@/lib/apps/session";
import { TITLE, TOUCH_BUTTON, Words } from "./parts";

export function ScreenView({ id }: { id?: string }) {
  const { state } = useAppSession();
  const { t } = useAppMessages();
  if (state.kind !== "ready") return null;
  const me = state.me;
  const entry = id ? me.screens.find((s) => s.id === id) : (me.screens.find((s) => s.tab) ?? me.screens[0]);
  if (!entry) return <p>{t(id ? "appsShell.notFound" : "appsShell.noScreen")}</p>;
  return <Screen key={entry.id} me={me} id={entry.id} title={entry.title} page={entry.page} />;
}

function Screen({ me, id, title, page }: { me: MyApp; id: string; title: string; page: boolean }) {
  const { org, app, tick, report, readAgain, screens: read } = useAppSession();
  const { t } = useAppMessages();
  // The digest is part of the name: what an older version declared is not shown for a newer one.
  const key = `${me.digest}/${id}`;
  const [screen, setScreen] = useState<AppScreen | undefined>(() => read.get(key));
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    let wanted = true;
    appApi.screen(org, app, id).then(
      (next) => {
        read.set(key, next);
        report();
        if (!wanted) return;
        setFailed(false);
        setScreen(next);
      },
      (error: unknown) => {
        if (!wanted) return;
        report(error);
        if (error instanceof ApiError && error.status === 404) {
          read.delete(key);
          setScreen(undefined);
        }
        setFailed(true);
      },
    );
    return () => {
      wanted = false;
    };
  }, [org, app, id, key, tick, report, read]);

  return (
    <>
      <title>{`${title} · ${me.name}`}</title>
      <h1 className={TITLE}>
        <Words>{title}</Words>
      </h1>
      {page && screen ? (
        <AppPage org={org} app={me} screen={screen} />
      ) : (
        screen?.blocks.map((block) => <BlockView key={block.id} org={org} app={me} screen={id} block={block} />)
      )}
      {!screen &&
        (failed ? (
          <>
            <p>{t("appsShell.failed")}</p>
            <button type="button" className={TOUCH_BUTTON("secondary")} onClick={readAgain}>
              {t("appsShell.retry")}
            </button>
          </>
        ) : (
          <p className="text-ink-muted">{t("appsShell.loading")}</p>
        ))}
    </>
  );
}
