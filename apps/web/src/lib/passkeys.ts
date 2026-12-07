// SPDX-License-Identifier: Apache-2.0
/**
 * Passkeys on a personal installation's relay door (ADR 0242 §4): what passes between the API's JSON and the
 * browser's WebAuthn.
 *
 * The API speaks WebAuthn's JSON (`PublicKeyCredentialCreationOptionsJSON`, `RegistrationResponseJSON`...), with
 * every binary value in base64url; `navigator.credentials` takes and gives `ArrayBuffer`s. A recent browser
 * converts both ways itself (`PublicKeyCredential.parseCreationOptionsFromJSON`, `toJSON()`); an older one gets
 * the same conversion written here, so that the console never depends on which one it runs in.
 */

/** What a step-up names on the relay door: a passkey assertion (`freshness.PASSKEY_REAUTH` in the API). */
export const PASSKEY_REAUTH = "POST /api/v1/auth/passkey";

type Json = Record<string, unknown>;

/** Base64url, without padding, as WebAuthn's JSON writes binary values. */
export function toBase64url(buffer: ArrayBuffer | ArrayBufferView): string {
  const bytes =
    buffer instanceof ArrayBuffer ? new Uint8Array(buffer) : new Uint8Array(buffer.buffer, buffer.byteOffset, buffer.byteLength);
  let binary = "";
  for (const byte of bytes) binary += String.fromCharCode(byte);
  return btoa(binary).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
}

/** The bytes of a base64url value, padded or not. */
export function fromBase64url(value: string): ArrayBuffer {
  const base64 = value.replace(/-/g, "+").replace(/_/g, "/");
  const binary = atob(base64 + "=".repeat((4 - (base64.length % 4)) % 4));
  const bytes = new Uint8Array(binary.length);
  for (let index = 0; index < binary.length; index += 1) bytes[index] = binary.charCodeAt(index);
  return bytes.buffer;
}

function descriptors(value: unknown): PublicKeyCredentialDescriptor[] | undefined {
  if (!Array.isArray(value)) return undefined;
  return value.map((item: Json) => ({
    type: "public-key" as const,
    id: fromBase64url(String(item.id)),
    ...(Array.isArray(item.transports) ? { transports: item.transports as AuthenticatorTransport[] } : {}),
  }));
}

type WithJsonParsers = {
  parseCreationOptionsFromJSON?: (json: unknown) => PublicKeyCredentialCreationOptions;
  parseRequestOptionsFromJSON?: (json: unknown) => PublicKeyCredentialRequestOptions;
};

function parsers(): WithJsonParsers {
  return (typeof PublicKeyCredential === "undefined" ? {} : PublicKeyCredential) as WithJsonParsers;
}

/** `navigator.credentials.create`'s options from the API's `public_key`. */
export function creationOptions(json: Json): PublicKeyCredentialCreationOptions {
  const native = parsers().parseCreationOptionsFromJSON;
  if (native) return native.call(PublicKeyCredential, json);
  const user = json.user as Json;
  return {
    ...(json as unknown as PublicKeyCredentialCreationOptions),
    challenge: fromBase64url(String(json.challenge)),
    user: { ...(user as unknown as PublicKeyCredentialUserEntity), id: fromBase64url(String(user.id)) },
    excludeCredentials: descriptors(json.excludeCredentials) ?? [],
  };
}

/** `navigator.credentials.get`'s options from the API's `public_key`. */
export function requestOptions(json: Json): PublicKeyCredentialRequestOptions {
  const native = parsers().parseRequestOptionsFromJSON;
  if (native) return native.call(PublicKeyCredential, json);
  return {
    ...(json as unknown as PublicKeyCredentialRequestOptions),
    challenge: fromBase64url(String(json.challenge)),
    ...(json.allowCredentials ? { allowCredentials: descriptors(json.allowCredentials) } : {}),
  };
}

type Attestation = AuthenticatorAttestationResponse & { getTransports?: () => string[] };

/** What the API verifies: `PublicKeyCredential.toJSON()`, or the same written out for a browser without it. */
export function credentialJson(credential: PublicKeyCredential): Json {
  const own = (credential as PublicKeyCredential & { toJSON?: () => unknown }).toJSON;
  if (typeof own === "function") return own.call(credential) as Json;
  const response = credential.response;
  const common = {
    id: credential.id,
    rawId: toBase64url(credential.rawId),
    type: credential.type,
    authenticatorAttachment: credential.authenticatorAttachment ?? null,
    clientExtensionResults: credential.getClientExtensionResults(),
  };
  if ("attestationObject" in response) {
    const attestation = response as Attestation;
    return {
      ...common,
      response: {
        clientDataJSON: toBase64url(attestation.clientDataJSON),
        attestationObject: toBase64url(attestation.attestationObject),
        transports: attestation.getTransports?.() ?? [],
      },
    };
  }
  const assertion = response as AuthenticatorAssertionResponse;
  return {
    ...common,
    response: {
      clientDataJSON: toBase64url(assertion.clientDataJSON),
      authenticatorData: toBase64url(assertion.authenticatorData),
      signature: toBase64url(assertion.signature),
      userHandle: assertion.userHandle ? toBase64url(assertion.userHandle) : null,
    },
  };
}

/** Whether this browser can use a passkey at all: WebAuthn, in a secure context. */
export function passkeysSupported(): boolean {
  return (
    typeof window !== "undefined" &&
    window.isSecureContext !== false &&
    typeof window.PublicKeyCredential !== "undefined" &&
    typeof navigator !== "undefined" &&
    typeof navigator.credentials?.create === "function"
  );
}

/** The browser's answer to `navigator.credentials.create`, or a plain error when the person cancelled. */
export async function createCredential(publicKey: Json): Promise<Json> {
  const created = await navigator.credentials.create({ publicKey: creationOptions(publicKey) });
  if (!created) throw new Error("no passkey was created");
  return credentialJson(created as PublicKeyCredential);
}

/** The browser's answer to `navigator.credentials.get`, or a plain error when the person cancelled. */
export async function getAssertion(publicKey: Json): Promise<Json> {
  const got = await navigator.credentials.get({ publicKey: requestOptions(publicKey) });
  if (!got) throw new Error("no passkey was used");
  return credentialJson(got as PublicKeyCredential);
}

/** Whether a refused gesture's step-up asks for a passkey (the relay door's way, ADR 0242 §4). */
export function asksForPasskey(problem: { errors?: unknown[] }): boolean {
  const first = (problem.errors ?? [])[0] as { error?: string; reauth?: string } | undefined;
  return first?.error === "step_up_required" && first.reauth === PASSKEY_REAUTH;
}

/** Why a ceremony stopped in the browser, in words: the person cancelled, or the browser refused. */
export function ceremonyFailure(error: unknown): string {
  if (error instanceof DOMException) {
    if (error.name === "NotAllowedError") return "The passkey was not used: the request was cancelled or timed out.";
    if (error.name === "InvalidStateError") return "This device already holds a passkey for this installation.";
    if (error.name === "SecurityError") return "This browser refused: passkeys work at the relay's https address only.";
  }
  return error instanceof Error ? error.message : String(error);
}
