// SPDX-License-Identifier: Apache-2.0
/** Lower case, accents off: "/resume" finds "/résumé". */
export const plain = (text: string) => text.normalize("NFD").replace(/\p{M}/gu, "").toLowerCase();
