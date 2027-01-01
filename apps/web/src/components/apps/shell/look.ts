// SPDX-License-Identifier: Apache-2.0
"use client";

/** The partner's colour as the accent of the whole tree, and the language on the root element. */
import { useEffect } from "react";
import { textOn } from "@/lib/apps/contrast";

export function useLook(colour: string | null | undefined, language: string | undefined) {
  useEffect(() => {
    if (language) document.documentElement.lang = language;
  }, [language]);
  useEffect(() => {
    if (!colour || !/^#[0-9a-f]{6}$/i.test(colour)) return;
    const style = document.documentElement.style;
    style.setProperty("--g-primary", colour);
    style.setProperty("--g-primary-hover", colour);
    style.setProperty("--g-primary-foreground", textOn(colour));
    return () => {
      for (const name of ["--g-primary", "--g-primary-hover", "--g-primary-foreground"]) style.removeProperty(name);
    };
  }, [colour]);
}
