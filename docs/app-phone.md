# Releasing the phone application of the apps

`:phone` (`apps/android/phone`, [ADR 0394](adr/0394-a-phone-reports-and-sends-for-an-app-and-decides-nothing.md)) is
released with the platform. What it does is in [android.md](android.md#the-application-of-the-people-of-apps).

## What a release gives

The release workflow runs `tools/android/release.sh` on the tag and adds to the release's page:

| File | What it is |
|:--|:--|
| `tranibor-phone-store-<version>.apk` | Asks for no message or call permission. |
| `tranibor-phone-direct-<version>.apk` | The build installed from a file: the one the partner's page gives. |
| `tranibor-phone-SHA256SUMS` | The SHA-256 of the two. |

The page lists, per file, its SHA-256 and every permission it asks for, read from the built file with
`aapt2 dump permissions`, and the SHA-256 of the signing certificate. The lists are
`tools/android/permissions-store.txt` and `permissions-direct.txt`: a file that asks for one more or one less
stops the release, so a change of permissions is a change of the list, reviewed with it.

`<version>` is the tag's without its `v`. Android installs an update only over a lower version code, which is
`MAJOR*10000 + MINOR*100 + PATCH`: MINOR and PATCH stay under 100.

The bundle for Google Play (`tranibor-phone-store-<version>.aab`) is made and **not sent** anywhere, nor
attached to the release: it is in the `phone-dist` artifact of the run, kept 90 days.

## What an administrator adds

Without these the release goes on, but **no application is published**: the job `phone application` builds the
files unsigned and warns that the key is missing. In the repository, under *Settings, Secrets and variables,
Actions*:

| Name | Kind | Holds |
|:--|:--|:--|
| `ANDROID_KEYSTORE_BASE64` | secret | the keystore file, base64 on one line (`base64 -w0 release.jks`) |
| `ANDROID_KEYSTORE_PASSWORD` | secret | the keystore's password |
| `ANDROID_KEY_ALIAS` | secret | the alias of the key in it |
| `ANDROID_KEY_PASSWORD` | secret | the key's password |
| `TRANIBOR_PHONE_HOSTS` | variable | the hosts whose invitation links open the application, separated by commas (`apps.example.com`) |

Some of the four secrets without the others fail the job, which names the missing ones. How to make the key is
in [android.md](android.md#sign-a-release). Keep a copy outside the repository: without it no later version
installs over this one.

`TRANIBOR_PHONE_HOSTS` is written into the application (`-Ptranibor.appHosts`). Without it the application
works, and a link opens in the browser; the person scans or pastes it instead.

## What the deployment sets

After a signed release, on the server:

| Setting | Value |
|:--|:--|
| `TRANIBOR_PHONE_APK_URL` | the https address of the `direct` file, the release's or a copy of yours |
| `TRANIBOR_PHONE_APK_SHA256` | its SHA-256, as on the release's page |
| `TRANIBOR_PHONE_APK_VERSION` | its version, `1.2.3` |

All three or none: a half or wrong offer stops the start. In the chart they go in `global.extraEnv`. And the
chart's `web.phoneCertSha256` (the console's `TRANIBOR_PHONE_CERT_SHA256`) takes the certificate's SHA-256
given on the release's page, so that `/.well-known/assetlinks.json` lets the links of the hosts above open
the application.

Then `/a/{org}/{app}/phone` gives the file, with its version and digest, and how to install it. Unset, that
page says that this server offers no application. An application already installed says on its account
screen that a newer version is out; it downloads nothing by itself.

## Google Play

Publishing is the owner's gesture, with its declarations: in the data safety form, none of the message
permissions, which the `store` build does not ask for.

Both builds have one application id, so a phone holds one of them. A file updates an application installed
from the store only if both are signed with the same key: give Google Play **this** key as the app signing key
(Play App Signing, *use your own key*) when the application is first created. With a key Google generates, the
two exclude each other: moving from one to the other means removing the application and signing in again.

## The same, by hand

```sh
export ANDROID_HOME=... ANDROID_KEYSTORE_BASE64=$(base64 -w0 release.jks) ANDROID_KEYSTORE_PASSWORD=... \
  ANDROID_KEY_ALIAS=tranibor ANDROID_KEY_PASSWORD=... TRANIBOR_PHONE_HOSTS=apps.example.com
tools/android/release.sh --version 1.2.3     # writes dist/phone/
```

CI runs the same script without a key on every change to the application (version `0.0.1`, artifact
`tranibor-phone`): the release itself runs on a tag only.

## Not proven

No release was made and no store was touched. Signing with the real key, the upload to a release's page, the
installation on a phone, the restricted-settings steps and App Links need a real release and a real phone.
