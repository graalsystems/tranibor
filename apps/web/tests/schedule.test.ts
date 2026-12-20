// SPDX-License-Identifier: Apache-2.0
/**
 * A schedule is a sentence (S102-13, ADR 0338 §3): the cron the form makes, read back as the form's choice, said in
 * English and in French, a cron the console cannot read given back as is with a note, and the next run of a
 * subscription estimated in its time zone. The French expectations are the point of these lines (`lang: fr-ok`).
 */
import { describe, expect, it } from "vitest";
import { cronOfDraft, DEFAULT_CRON, describeSchedule, draftOfCron, nextRun, runDate } from "@/lib/schedule";

const en = (cron: string, zone: string | null = null) => describeSchedule(cron, zone, "en");
const fr = (cron: string, zone: string | null = null) => describeSchedule(cron, zone, "fr");

describe("describeSchedule", () => {
  it("says one day of the week at a time", () => {
    expect(en("0 13 * * 4")).toEqual({ readable: true, sentence: "Every Thursday at 13:00" });
    expect(fr("0 13 * * 4")).toEqual({ readable: true, sentence: "Tous les jeudis à 13 h 00" }); // lang: fr-ok
  });

  it("says several days, Monday first, whatever the cron's order", () => {
    expect(en("30 7 * * 4,1")).toEqual({ readable: true, sentence: "Every Monday and Thursday at 7:30" });
    expect(fr("30 7 * * 4,1").sentence).toBe("Tous les lundis et jeudis à 7 h 30"); // lang: fr-ok
    expect(en("0 9 * * 0,1,3").sentence).toBe("Every Monday, Wednesday and Sunday at 9:00");
  });

  it("reads Sunday as 0 or 7, day names and ranges", () => {
    expect(en("0 8 * * 7").sentence).toBe("Every Sunday at 8:00");
    expect(en("0 8 * * SUN").sentence).toBe("Every Sunday at 8:00");
    expect(en("0 8 * * mon-wed").sentence).toBe("Every Monday, Tuesday and Wednesday at 8:00");
    expect(en("0 8 * * 6-7").sentence).toBe("Every Saturday and Sunday at 8:00");
  });

  it("says every day and every weekday", () => {
    expect(en("15 6 * * *").sentence).toBe("Every day at 6:15");
    expect(en("15 6 * * 0-6").sentence).toBe("Every day at 6:15");
    expect(fr("15 6 * * *").sentence).toBe("Tous les jours à 6 h 15"); // lang: fr-ok
    expect(en("30 7 * * 1-5").sentence).toBe("Every weekday, Monday to Friday, at 7:30");
    expect(fr("30 7 * * 1-5").sentence).toBe("Du lundi au vendredi à 7 h 30"); // lang: fr-ok
  });

  it("says a day of the month with the language's ordinal", () => {
    expect(en("0 9 1 * *").sentence).toBe("On the 1st of every month at 9:00");
    expect(en("0 9 2 * *").sentence).toBe("On the 2nd of every month at 9:00");
    expect(en("0 9 3 * *").sentence).toBe("On the 3rd of every month at 9:00");
    expect(en("0 9 11 * *").sentence).toBe("On the 11th of every month at 9:00");
    expect(en("0 9 22 * *").sentence).toBe("On the 22nd of every month at 9:00");
    expect(en("0 9 31 * *").sentence).toBe("On the 31st of every month at 9:00");
    expect(fr("0 9 1 * *").sentence).toBe("Le 1er de chaque mois à 9 h 00"); // lang: fr-ok
    expect(fr("0 9 15 * *").sentence).toBe("Le 15 de chaque mois à 9 h 00"); // lang: fr-ok
  });

  it("says several hours and every hour", () => {
    expect(en("0 9,17 * * 1").sentence).toBe("Every Monday at 9:00 and 17:00");
    expect(en("5 * * * *").sentence).toBe("Every hour, at minute 5");
    expect(fr("5 * * * *").sentence).toBe("Toutes les heures, à la minute 5"); // lang: fr-ok
  });

  it("names the time zone it is read in", () => {
    expect(en("0 13 * * 4", "Europe/Paris").sentence).toBe("Every Thursday at 13:00 (Europe/Paris)");
    expect(en("0 13 * * 4", " ").sentence).toBe("Every Thursday at 13:00");
  });

  it("gives back a cron it cannot read as is, with a note, never guessed", () => {
    for (const cron of ["*/15 * * * *", "0 */2 * * *", "0 9 1 * 1", "0 9 * 1 *", "0 9 * * 1/2", "0 25 * * 1", "60 9 * * 1", "0 9 * * 8", "0 9 32 * *", "0 9 * * 5-1", "nonsense", "0 9 * * * *", "0 9 L * *", "0 * * * 1"]) {
      const said = en(cron, "UTC");
      expect(said.readable, cron).toBe(false);
      expect(said.sentence, cron).toBe(`${cron} (UTC): a cron the console cannot say in words, it runs as written`);
    }
    expect(fr("*/15 * * * *").sentence).toBe("*/15 * * * * : un cron que la console ne sait pas dire en mots, il s'exécute tel qu'écrit"); // lang: fr-ok
  });
});

describe("the form's cron", () => {
  it("makes `m h * * dow` and `m h dom * *`", () => {
    expect(cronOfDraft({ repeat: "weekly", days: [4], dayOfMonth: 1, time: "13:00" })).toBe("0 13 * * 4");
    expect(cronOfDraft({ repeat: "weekly", days: [4, 1, 4], dayOfMonth: 1, time: "07:30" })).toBe("30 7 * * 1,4");
    expect(cronOfDraft({ repeat: "weekly", days: [0, 1, 2, 3, 4, 5, 6], dayOfMonth: 1, time: "06:00" })).toBe("0 6 * * *");
    expect(cronOfDraft({ repeat: "weekly", days: [], dayOfMonth: 1, time: "06:00" })).toBe("0 6 * * 1");
    expect(cronOfDraft({ repeat: "monthly", days: [1], dayOfMonth: 1, time: "09:00" })).toBe("0 9 1 * *");
    expect(cronOfDraft({ repeat: "monthly", days: [1], dayOfMonth: 40, time: "09:05" })).toBe("5 9 28 * *");
  });

  it("reads back what it makes, and refuses what it cannot make", () => {
    expect(draftOfCron(DEFAULT_CRON)).toEqual({ repeat: "weekly", days: [1], dayOfMonth: 1, time: "07:00" });
    expect(draftOfCron("30 7 * * 4,1")).toEqual({ repeat: "weekly", days: [1, 4], dayOfMonth: 1, time: "07:30" });
    expect(draftOfCron("0 9 15 * *")).toEqual({ repeat: "monthly", days: [1], dayOfMonth: 15, time: "09:00" });
    expect(draftOfCron("0 9 29 * *")).toBeNull();
    expect(draftOfCron("0 9,17 * * 1")).toBeNull();
    expect(draftOfCron("5 * * * *")).toBeNull();
    expect(draftOfCron("*/5 * * * *")).toBeNull();
    for (const cron of ["0 13 * * 4", "30 7 * * 1,4", "0 6 * * *", "0 9 1 * *"]) expect(cronOfDraft(draftOfCron(cron)!)).toBe(cron);
  });
});

describe("the next run", () => {
  it("is the next matching wall-clock time in the schedule's zone", () => {
    // Sunday 20 December 2026, 10:00 UTC; Paris is UTC+1 in winter.
    const from = new Date("2026-12-20T10:00:00Z");
    expect(nextRun("0 13 * * 4", "Europe/Paris", from)?.toISOString()).toBe("2026-12-24T12:00:00.000Z");
    expect(nextRun("0 13 * * 4", "UTC", from)?.toISOString()).toBe("2026-12-24T13:00:00.000Z");
    expect(nextRun("0 12 * * 0", "UTC", from)?.toISOString()).toBe("2026-12-20T12:00:00.000Z");
    expect(nextRun("0 10 * * 0", "UTC", from)?.toISOString()).toBe("2026-12-27T10:00:00.000Z");
    expect(nextRun("0 9 1 * *", "Europe/Paris", from)?.toISOString()).toBe("2027-01-01T08:00:00.000Z");
    expect(nextRun("30 * * * *", "UTC", from)?.toISOString()).toBe("2026-12-20T10:30:00.000Z");
    expect(nextRun("0 9 31 * *", "UTC", new Date("2027-01-31T10:00:00Z"))?.toISOString()).toBe("2027-03-31T09:00:00.000Z");
  });

  it("follows the zone's summer time", () => {
    // Paris moves to UTC+2 on 28 March 2027.
    expect(nextRun("0 13 * * 4", "Europe/Paris", new Date("2027-03-26T00:00:00Z"))?.toISOString()).toBe("2027-04-01T11:00:00.000Z");
    expect(nextRun("0 7 * * *", "America/New_York", new Date("2026-07-01T00:00:00Z"))?.toISOString()).toBe("2026-07-01T11:00:00.000Z");
  });

  it("is unknown for a cron or a zone the console cannot read", () => {
    expect(nextRun("*/5 * * * *", "UTC")).toBeNull();
    expect(nextRun("0 9 * * 1", "Not/AZone")).toBeNull();
  });

  it("is said in the schedule's zone", () => {
    expect(runDate("2026-12-24T12:00:00Z", "Europe/Paris", "en")).toBe("Thursday 24 December at 13:00");
    expect(runDate("2026-12-24T12:00:00Z", "Europe/Paris", "fr")).toBe("jeudi 24 décembre à 13:00"); // lang: fr-ok
  });
});
