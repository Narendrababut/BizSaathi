# BizSaathi Android app (Google Play)

A **Trusted Web Activity (TWA)**: a small Android app that opens the BizSaathi web app in Chrome, full screen,
with no address bar. There is no second codebase: every change to the web app reaches the Play app at once.
Built on Google's [android-browser-helper](https://github.com/GoogleChrome/android-browser-helper) (the library
behind Bubblewrap).

| | |
|---|---|
| Package | `in.bizsaathi.app` (permanent once published) |
| Opens | `https://<host>/app?twa=1` (`-PtwaHost=`, default the staging host) |
| Target / min SDK | 36 (Android 16, required by Play since 31 Aug 2026) / 24 |
| Signing | upload key from repository secrets; Google re-signs for users (Play App Signing) |

## How the full-screen trust works

Chrome shows the app without an address bar only if `https://<host>/.well-known/assetlinks.json`
(`app/web/legal.py`) lists this package and the SHA-256 fingerprint of the key the installed app is signed with.
Set on the server (DigitalOcean env vars, not secrets):

- `ANDROID_PACKAGE` = `in.bizsaathi.app` (the default)
- `ANDROID_CERT_SHA256` = comma-separated fingerprints. The default is the **upload key**. After the first upload,
  Play Console > Test and release > App integrity > App signing shows Google's **App signing key** fingerprint:
  add it, or the app installed from Play shows an address bar.

## Building

GitHub Actions > **Android app** > Run workflow (host + version name). The run's artifact has
`app-release.aab` (upload this to Play Console) and `app-release.apk` (to try on a phone directly).
`versionCode` = the workflow run number, so it always goes up.

Repository secrets (Settings > Secrets and variables > Actions):

- `ANDROID_KEYSTORE_B64`: the upload keystore, base64 (`base64 -w0 bizsaathi-upload.jks`)
- `ANDROID_KEYSTORE_PASSWORD`: its password (key alias `upload`, same password)

Never commit the keystore: this repository is public. Keep a copy offline. If the upload key is lost, Play
Console can reset it (App integrity > Request upload key reset).

Locally (needs JDK 17 + Android SDK 36): `gradle -p android bundleRelease -PtwaHost=<host>`.

## Play policy notes

- **Payments:** Play doesn't allow selling a digital subscription through our own payment page inside a Play
  app (India: Play billing must at least be offered alongside). So app.js hides the plan purchase parts
  (`[data-buy]`) when the page was opened by the app (`?twa=1` or an `android-app://` referrer, kept in
  sessionStorage), and shows `[data-play-note]`. Owners still buy plans on the web or by WhatsApp.
- **Account deletion:** in the app at Shop settings > Delete my account (`/app/settings/delete`), and the public
  page `/delete-account` for the Data safety form.
- Privacy notice `/privacy`, terms `/terms`.
