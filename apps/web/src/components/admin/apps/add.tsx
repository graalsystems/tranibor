// SPDX-License-Identifier: Apache-2.0
"use client";

/**
 * A new customer in one form and one request (S112-34, ADR 0393). A connector's secrets are not asked
 * here: they are typed in the connectors' page and go to the store.
 */
import { useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useRef, useState } from "react";
import type { AppInstall, AppInstallation, InstallableApp } from "@tranibor/contracts/api";
import { MemberPicker } from "@/components/pickers/directory";
import { defaultValues, missingFields, SchemaForm, type JsonSchema } from "@/components/schema-form";
import { Button, Card, ErrorNote, Input, ReadState, Select } from "@/components/ui";
import { orgAppApi } from "@/lib/apps/api";
import { LANGUAGE_NAMES, useMessages } from "@/lib/i18n";
import { useSession } from "@/lib/session";
import { AdminOnly, customerHref, said } from "./common";
import { InvitationLink, InviteFields, invitationOf, NOBODY } from "./invite";
import { LookFields, type Look } from "./look";
import { MissingList } from "./missing";

const PROJECT_ROLES = ["project_owner", "contributor", "approver", "viewer"] as const;
type ProjectRole = (typeof PROJECT_ROLES)[number];
/** The contract's rule for a customer's short name (`AppInstall.slug`). */
const SLUG = /^[a-z0-9][a-z0-9-]{0,62}$/;

export const slugOf = (name: string): string =>
  name
    .normalize("NFD")
    .replace(/\p{Diacritic}/gu, "")
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-+/, "")
    .slice(0, 63)
    .replace(/-+$/, "");

/** `randomUUID` needs a secure origin, and the console is also served over plain HTTP. */
const newKey = () => globalThis.crypto?.randomUUID?.() ?? `${Date.now().toString(36)}-${Math.random().toString(36).slice(2)}`;

export function AddCustomer() {
  return <AdminOnly>{(org) => <AddForm org={org} />}</AdminOnly>;
}

function AddForm({ org }: { org: string }) {
  const { t } = useMessages();
  const apps = useQuery({ queryKey: ["apps", org, "installable"], queryFn: () => orgAppApi.installable(org) });
  if (!apps.data) return <ReadState lecture={apps} quoi={t("appsAdmin.add.apps")} />;
  if (apps.data.items.length === 0)
    return (
      <p className="text-sm">
        {t("appsAdmin.add.noApps")}{" "}
        <Link href="/library/plugins" className="underline">
          {t("appsAdmin.getPlugins")}
        </Link>
      </p>
    );
  return <Form org={org} apps={apps.data.items} />;
}

function Form({ org, apps }: { org: string; apps: InstallableApp[] }) {
  const { t, locale } = useMessages();
  const { me } = useSession();
  const client = useQueryClient();
  const [chosen, setChosen] = useState(0);
  const app = apps[chosen]!;
  const schema = app.settings as JsonSchema;
  const [customer, setCustomer] = useState("");
  const [typedSlug, setTypedSlug] = useState<string | null>(null);
  const [reference, setReference] = useState("");
  const [language, setLanguage] = useState<"en" | "fr">(app.language ?? (locale === "fr" ? "fr" : "en"));
  const [timeZone, setTimeZone] = useState(() => Intl.DateTimeFormat().resolvedOptions().timeZone);
  const [settings, setSettings] = useState<Record<string, unknown>>(() => defaultValues(schema));
  const [look, setLook] = useState<Look>({});
  // Whoever adds the customer is proposed as its owner, and may take themselves off (ADR 0393).
  const [team, setTeam] = useState<{ user: string; role: ProjectRole }[]>(() => [
    { user: me?.id ?? "", role: "project_owner" },
  ]);
  const [first, setFirst] = useState(NOBODY);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [made, setMade] = useState<AppInstallation | null>(null);
  // One key per request's content: a retry is the same customer, a corrected form is another request.
  const sent = useRef({ body: "", key: "" });

  const slug = typedSlug ?? slugOf(customer);
  const chosenTeam = team.filter((row) => row.user);
  const owned = chosenTeam.some((row) => row.role === "project_owner");
  const ready = customer.trim() !== "" && SLUG.test(slug) && owned && missingFields(schema, settings).length === 0;

  async function create() {
    const body: AppInstall = {
      plugin: app.plugin,
      app: app.app,
      slug,
      customer: customer.trim(),
      language,
      time_zone: timeZone,
      settings,
      team: chosenTeam,
      ...(reference.trim() ? { reference: reference.trim() } : {}),
      ...(look.colour || look.logo ? { look } : {}),
      ...(first.email.trim() ? { people: [invitationOf(first, app.roles)] } : {}),
    };
    const written = JSON.stringify(body);
    if (sent.current.body !== written) sent.current = { body: written, key: newKey() };
    setBusy(true);
    setError(null);
    try {
      setMade(await orgAppApi.install(org, body, sent.current.key));
      await client.invalidateQueries({ queryKey: ["apps", org] });
    } catch (cause) {
      setError(said(cause, t("appsAdmin.refused")));
    } finally {
      setBusy(false);
    }
  }

  if (made)
    return (
      <Added org={org} made={made} invited={first.email.trim() !== ""} />
    );

  const field = (label: string, control: React.ReactNode, hint?: string) => (
    <div className="space-y-1">
      {/* The hint stays out of the label: it is not the field's name. */}
      <label className="block space-y-1">
        <span className="text-xs text-ink-muted">{label}</span>
        {control}
      </label>
      {hint && <p className="text-xs text-ink-muted">{hint}</p>}
    </div>
  );

  return (
    <Card title={t("appsAdmin.addCustomer")}>
      <form
        className="space-y-5 text-sm"
        onSubmit={(event) => {
          event.preventDefault();
          if (ready && !busy) void create();
        }}
      >
        <div className="grid gap-3 md:grid-cols-2">
          {field(
            t("appsAdmin.add.app"),
            <Select
              value={chosen}
              onChange={(event) => {
                const next = Number(event.target.value);
                setChosen(next);
                setSettings(defaultValues(apps[next]!.settings as JsonSchema));
                setLanguage(apps[next]!.language ?? language);
                setFirst({ ...first, role: "" });
              }}
            >
              {apps.map((each, index) => (
                <option key={`${each.plugin}/${each.app}`} value={index}>
                  {each.display}
                </option>
              ))}
            </Select>,
            app.description ?? undefined,
          )}
          {field(
            t("appsAdmin.add.name"),
            <Input required maxLength={120} value={customer} onChange={(event) => setCustomer(event.target.value)} />,
          )}
          {field(
            t("appsAdmin.add.slug"),
            <Input required maxLength={63} value={slug} onChange={(event) => setTypedSlug(event.target.value)} aria-invalid={slug !== "" && !SLUG.test(slug)} />,
            t("appsAdmin.add.slugHelp"),
          )}
          {field(
            t("appsAdmin.add.reference"),
            <Input maxLength={120} value={reference} onChange={(event) => setReference(event.target.value)} />,
          )}
          {field(
            t("appsAdmin.add.language"),
            <Select value={language} onChange={(event) => setLanguage(event.target.value === "fr" ? "fr" : "en")}>
              <option value="en">{LANGUAGE_NAMES.en}</option>
              <option value="fr">{LANGUAGE_NAMES.fr}</option>
            </Select>,
          )}
          {field(
            t("appsAdmin.add.timeZone"),
            <Select value={timeZone} onChange={(event) => setTimeZone(event.target.value)}>
              {[...new Set([timeZone, ...Intl.supportedValuesOf("timeZone")])].map((zone) => (
                <option key={zone} value={zone}>
                  {zone}
                </option>
              ))}
            </Select>,
          )}
        </div>

        {Object.keys(schema.properties ?? {}).length > 0 && (
          <fieldset className="space-y-2">
            <legend className="text-sm font-medium">{t("appsAdmin.add.settings")}</legend>
            <SchemaForm key={chosen} schema={schema} value={settings} onChange={setSettings} org={org} />
          </fieldset>
        )}

        <LookFields customer={customer} value={look} onChange={setLook} />

        <fieldset className="space-y-2">
          <legend className="text-sm font-medium">{t("appsAdmin.add.team")}</legend>
          <p className="text-xs text-ink-muted">{t("appsAdmin.add.teamHelp")}</p>
          {team.map((row, index) => {
            const set = (next: Partial<typeof row>) => setTeam(team.map((each, at) => (at === index ? { ...row, ...next } : each)));
            return (
              <div key={index} className="flex flex-wrap items-center gap-2">
                <div className="min-w-56 flex-1">
                  <MemberPicker
                    org={org}
                    by="user_id"
                    aria-label={t("appsAdmin.add.teammate")}
                    value={row.user}
                    onChange={(user) => set({ user })}
                  />
                </div>
                <Select
                  className="w-auto"
                  aria-label={t("appsAdmin.add.teamRole")}
                  value={row.role}
                  onChange={(event) => set({ role: event.target.value as ProjectRole })}
                >
                  {PROJECT_ROLES.map((role) => (
                    <option key={role} value={role}>
                      {t(`appsAdmin.role.${role}`)}
                    </option>
                  ))}
                </Select>
                <Button size="sm" onClick={() => setTeam(team.filter((_, at) => at !== index))}>
                  {t("appsAdmin.remove")}
                </Button>
              </div>
            );
          })}
          <Button size="sm" onClick={() => setTeam([...team, { user: "", role: "viewer" }])}>
            {t("appsAdmin.add.addTeammate")}
          </Button>
          {!owned && <ErrorNote>{t("appsAdmin.add.needOwner")}</ErrorNote>}
        </fieldset>

        <fieldset className="space-y-2">
          <legend className="text-sm font-medium">{t("appsAdmin.add.first")}</legend>
          <InviteFields org={org} roles={app.roles} value={first} onChange={setFirst} />
        </fieldset>

        {error && <ErrorNote>{error}</ErrorNote>}
        <Button type="submit" tone="accent" disabled={!ready || busy}>
          {busy ? t("appsAdmin.add.creating") : t("appsAdmin.add.create")}
        </Button>
      </form>
    </Card>
  );
}

/** The first answer of `installApp`: the links it gives are kept here and nowhere else. */
function Added({ org, made, invited }: { org: string; made: AppInstallation; invited: boolean }) {
  const { t } = useMessages();
  // What a gesture below repaired is read again; the links stay, a second reading carries none.
  const now = useQuery({
    queryKey: ["apps", org, "one", made.slug],
    queryFn: () => orgAppApi.installation(org, made.slug),
    initialData: made,
    staleTime: Infinity,
  });
  return (
    <div className="space-y-4">
      <Card title={t("appsAdmin.add.done", { name: made.customer })}>
        <div className="space-y-3">
          {made.invitations?.map((created) => <InvitationLink key={created.invitation.id} created={created} />)}
          {invited && !made.invitations?.length && <p className="text-sm">{t("appsAdmin.add.linkGone")}</p>}
          <Link href={customerHref(made.slug)} className="text-sm underline">
            {t("appsAdmin.add.see")}
          </Link>
        </div>
      </Card>
      <Card title={t("appsAdmin.customer.missing")}>
        <MissingList org={org} installation={now.data} onChanged={() => void now.refetch()} />
      </Card>
    </div>
  );
}
