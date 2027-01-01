// SPDX-License-Identifier: Apache-2.0
/**
 * Apps (ADR 0391-0396): one typed function per operation of the contract, tag `apps`. No component here,
 * and nothing calls these yet: each operation names the story that serves it in
 * `apps/api/tests/test_contract_conformance.py`.
 */
import { API_BASE, fileAt, request } from "@/lib/api";
import type {
  AppExport as AppExportFile,
  AppBlock,
  AppCard,
  AppCodeRequest,
  AppConversation,
  AppConversationStart,
  AppDecision,
  AppDecisionReceipt,
  AppDevice,
  AppDeviceUpdate,
  AppInstall,
  AppInstallation,
  AppInstallationPage,
  AppInstallationUpdate,
  AppInvitationCreate,
  AppInvitationCreated,
  AppJoin,
  AppMessage,
  AppPageAddress,
  AppPeople,
  AppPhoneEventReceipts,
  AppPhoneEvents,
  AppPhoneMessageReport,
  AppPhoneMessages,
  AppPushSubscriptions,
  AppQuestionAnswer,
  AppQuestionList,
  AppRollout,
  AppRolloutControl,
  AppRolloutPage,
  AppRolloutStart,
  AppScreen,
  AppSignIn,
  AppSignedIn,
  AppStart,
  AppStarted,
  AppTranscription,
  AppUpload,
  InstallableAppList,
  MyApp,
  MyAppAccount,
  PublicApp,
  PushSubscriptionCreate,
  PushSubscriptionDevice,
} from "@tranibor/contracts/api";

const part = encodeURIComponent;

const json = (method: string, body?: unknown, key?: string): RequestInit => ({
  method,
  ...(body === undefined ? {} : { body: JSON.stringify(body) }),
  ...(key ? { headers: { "Idempotency-Key": key } } : {}),
});

const form = (file: Blob, name: string): RequestInit => {
  const body = new FormData();
  body.append("file", file, name);
  return { method: "POST", body };
};

/** `q`, `cursor`, `limit` and the like, without the ones not said. */
const query = (params: Record<string, string | number | undefined>): string => {
  const said = new URLSearchParams();
  for (const [name, value] of Object.entries(params)) {
    if (value !== undefined) said.set(name, String(value));
  }
  const text = said.toString();
  return text ? `?${text}` : "";
};

/** Where a card was read from: an item and its files are asked for through a block of a screen. */
export type AppSource = { screen: string; block: string };

/** A person of an app, in the app. */
export const appApi = {
  me: (org: string, app: string) =>
    request<MyApp>(`/me/apps/${part(org)}/${part(app)}`),
  screen: (org: string, app: string, screen: string) =>
    request<AppScreen>(
      `/me/apps/${part(org)}/${part(app)}/screens/${part(screen)}`,
    ),
  block: (
    org: string,
    app: string,
    screen: string,
    block: string,
    cursor?: string,
  ) =>
    request<AppBlock>(
      `/me/apps/${part(org)}/${part(app)}/screens/${part(screen)}/blocks/${part(block)}${query({ cursor })}`,
    ),
  item: (org: string, app: string, item: string, from: AppSource) =>
    request<AppCard>(
      `/me/apps/${part(org)}/${part(app)}/items/${part(item)}${query(from)}`,
    ),
  itemFile: (
    org: string,
    app: string,
    item: string,
    file: string,
    from: AppSource,
  ) =>
    fileAt(
      `/me/apps/${part(org)}/${part(app)}/items/${part(item)}/files/${part(file)}${query(from)}`,
    ),
  decide: (
    org: string,
    app: string,
    item: string,
    body: AppDecision,
    key: string,
  ) =>
    request<AppDecisionReceipt>(
      `/me/apps/${part(org)}/${part(app)}/items/${part(item)}/decisions`,
      json("POST", body, key),
    ),
  start: (org: string, app: string, body: AppStart, key: string) =>
    request<AppStarted>(
      `/me/apps/${part(org)}/${part(app)}/starts`,
      json("POST", body, key),
    ),
  upload: (org: string, app: string, file: Blob, name: string) =>
    request<AppUpload>(
      `/me/apps/${part(org)}/${part(app)}/uploads`,
      form(file, name),
    ),
  transcribe: (org: string, app: string, file: Blob, name: string) =>
    request<AppTranscription>(
      `/me/apps/${part(org)}/${part(app)}/transcriptions`,
      form(file, name),
    ),
  /** The address an `EventSource` listens at. */
  streamUrl: (org: string, app: string) =>
    `${API_BASE}/me/apps/${part(org)}/${part(app)}/events/stream`,
  openPage: (org: string, app: string, screen: string) =>
    request<AppPageAddress>(
      `/me/apps/${part(org)}/${part(app)}/screens/${part(screen)}/page`,
      json("POST"),
    ),

  pushSubscriptions: (org: string, app: string) =>
    request<AppPushSubscriptions>(
      `/me/apps/${part(org)}/${part(app)}/push-subscriptions`,
    ),
  registerPushSubscription: (
    org: string,
    app: string,
    body: PushSubscriptionCreate,
  ) =>
    request<PushSubscriptionDevice>(
      `/me/apps/${part(org)}/${part(app)}/push-subscriptions`,
      json("POST", body),
    ),
  deletePushSubscription: (org: string, app: string, id: string) =>
    request<void>(
      `/me/apps/${part(org)}/${part(app)}/push-subscriptions/${part(id)}`,
      json("DELETE"),
    ),

  account: (org: string, app: string) =>
    request<MyAppAccount>(`/me/apps/${part(org)}/${part(app)}/account`),
  questions: (org: string, app: string) =>
    request<AppQuestionList>(`/me/apps/${part(org)}/${part(app)}/questions`),
  answerQuestion: (
    org: string,
    app: string,
    id: string,
    body: AppQuestionAnswer,
  ) =>
    request<void>(
      `/me/apps/${part(org)}/${part(app)}/questions/${part(id)}`,
      json("POST", body),
    ),
  endSession: (org: string, app: string, id: string) =>
    request<void>(
      `/me/apps/${part(org)}/${part(app)}/sessions/${part(id)}`,
      json("DELETE"),
    ),
  signOut: (org: string, app: string) =>
    request<void>(
      `/me/apps/${part(org)}/${part(app)}/sign-out`,
      json("POST"),
    ),

  registerDevice: (org: string, app: string, body: AppDeviceUpdate) =>
    request<AppDevice>(
      `/me/apps/${part(org)}/${part(app)}/device`,
      json("PUT", body),
    ),
  reportPhoneEvents: (org: string, app: string, body: AppPhoneEvents) =>
    request<AppPhoneEventReceipts>(
      `/me/apps/${part(org)}/${part(app)}/device/events`,
      json("POST", body),
    ),
  claimPhoneMessages: (org: string, app: string) =>
    request<AppPhoneMessages>(
      `/me/apps/${part(org)}/${part(app)}/device/outbox/claims`,
      json("POST"),
    ),
  reportPhoneMessage: (
    org: string,
    app: string,
    message: string,
    body: AppPhoneMessageReport,
  ) =>
    request<void>(
      `/me/apps/${part(org)}/${part(app)}/device/outbox/${part(message)}/report`,
      json("POST", body),
    ),

  startConversation: (org: string, app: string, body: AppConversationStart) =>
    request<AppConversation>(
      `/me/apps/${part(org)}/${part(app)}/conversations`,
      json("POST", body),
    ),
  conversation: (org: string, app: string, id: string) =>
    request<AppConversation>(
      `/me/apps/${part(org)}/${part(app)}/conversations/${part(id)}`,
    ),
  sendMessage: (org: string, app: string, id: string, body: AppMessage) =>
    request<AppConversation>(
      `/me/apps/${part(org)}/${part(app)}/conversations/${part(id)}/messages`,
      json("POST", body),
    ),
};

/** Coming into an app, before there is a session. */
export const publicAppApi = {
  app: (org: string, app: string) =>
    request<PublicApp>(`/public/apps/${part(org)}/${part(app)}`),
  manifestUrl: (org: string, app: string) =>
    `${API_BASE}/public/apps/${part(org)}/${part(app)}/manifest`,
  iconUrl: (org: string, app: string) =>
    `${API_BASE}/public/apps/${part(org)}/${part(app)}/icon`,
  join: (org: string, app: string, body: AppJoin) =>
    request<AppSignedIn>(
      `/public/apps/${part(org)}/${part(app)}/join`,
      json("POST", body),
    ),
  askSignInCode: (org: string, app: string, body: AppCodeRequest) =>
    request<void>(
      `/public/apps/${part(org)}/${part(app)}/sign-in-codes`,
      json("POST", body),
    ),
  signIn: (org: string, app: string, body: AppSignIn) =>
    request<AppSignedIn>(
      `/public/apps/${part(org)}/${part(app)}/sign-in`,
      json("POST", body),
    ),
};

export type AppInstallationFilter = {
  cursor?: string;
  limit?: number;
  q?: string;
  app?: string;
  version?: string;
  status?: string;
};

/** The administrator of an organisation, in the console. */
export const orgAppApi = {
  installable: (org: string) =>
    request<InstallableAppList>(`/orgs/${part(org)}/app-catalogue`),
  installations: (org: string, filter: AppInstallationFilter = {}) =>
    request<AppInstallationPage>(`/orgs/${part(org)}/apps${query(filter)}`),
  install: (org: string, body: AppInstall, key: string) =>
    request<AppInstallation>(
      `/orgs/${part(org)}/apps`,
      json("POST", body, key),
    ),
  installation: (org: string, app: string) =>
    request<AppInstallation>(`/orgs/${part(org)}/apps/${part(app)}`),
  updateInstallation: (
    org: string,
    app: string,
    body: AppInstallationUpdate,
  ) =>
    request<AppInstallation>(
      `/orgs/${part(org)}/apps/${part(app)}`,
      json("PATCH", body),
    ),
  removeInstallation: (org: string, app: string) =>
    request<void>(`/orgs/${part(org)}/apps/${part(app)}`, json("DELETE")),

  people: (org: string, app: string) =>
    request<AppPeople>(`/orgs/${part(org)}/apps/${part(app)}/people`),
  invite: (org: string, app: string, body: AppInvitationCreate) =>
    request<AppInvitationCreated>(
      `/orgs/${part(org)}/apps/${part(app)}/invitations`,
      json("POST", body),
    ),
  revokeInvitation: (org: string, app: string, id: string) =>
    request<void>(
      `/orgs/${part(org)}/apps/${part(app)}/invitations/${part(id)}`,
      json("DELETE"),
    ),
  removePerson: (org: string, app: string, id: string) =>
    request<void>(
      `/orgs/${part(org)}/apps/${part(app)}/people/${part(id)}`,
      json("DELETE"),
    ),

  rollouts: (org: string, page: { cursor?: string; limit?: number } = {}) =>
    request<AppRolloutPage>(`/orgs/${part(org)}/app-rollouts${query(page)}`),
  startRollout: (org: string, body: AppRolloutStart) =>
    request<AppRollout>(
      `/orgs/${part(org)}/app-rollouts`,
      json("POST", body),
    ),
  rollout: (org: string, id: string) =>
    request<AppRollout>(`/orgs/${part(org)}/app-rollouts/${part(id)}`),
  controlRollout: (org: string, id: string, body: AppRolloutControl) =>
    request<AppRollout>(
      `/orgs/${part(org)}/app-rollouts/${part(id)}/control`,
      json("POST", body),
    ),

  exportCustomer: (org: string, app: string) =>
    request<AppExportFile>(
      `/orgs/${part(org)}/apps/${part(app)}/exports`,
      json("POST"),
    ),
  export: (org: string, app: string, id: string) =>
    request<AppExportFile>(
      `/orgs/${part(org)}/apps/${part(app)}/exports/${part(id)}`,
    ),
  exportFile: (org: string, app: string, id: string) =>
    fileAt(`/orgs/${part(org)}/apps/${part(app)}/exports/${part(id)}/file`),
  /** One month's usage by installed app, as CSV; `month` is `YYYY-MM`. */
  usage: (org: string, month: string) =>
    fileAt(`/orgs/${part(org)}/app-usage${query({ month })}`),
};
