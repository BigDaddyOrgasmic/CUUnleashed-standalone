# Unleashed Android shell

The web app runs unchanged in a WebView, and a native `BluetoothGatt` bridge stands in
for Web Bluetooth (Android WebView has none, and Chromium's GATT path stalls on repeated
connects). `make web` injects `software/web/src/runtime/native-bluetooth.mjs`, which installs a
Web Bluetooth subset only when the `ChameleonNative` bridge exists; in a desktop browser the same
bundle keeps the real `navigator.bluetooth`, and on iOS Bluefy keeps working.

## Build

```sh
./scripts/install-sdk.sh                  # JDK 21, SDK platform 35, build-tools 36.0.0
cd ../.. && ./dev cdn                     # rebuild .cache/web after any change in software/web
cd software/android
export CU_KEYSTORE_PASS=...               # first `make apk` creates ~/.config/chameleon-app/release.jks
make apk                                  # offline build, dist/unleashed-web.apk
make apk NETWORK=1                        # adds INTERNET, dist/unleashed-web-online.apk
adb install -r dist/unleashed-web.apk
```

The offline build declares no network permission. The online build adds INTERNET so the
release list can load; the page still probes reachability and falls back to a local ZIP, so a
revoked permission (GrapheneOS per-app toggle) degrades instead of breaking. `make apk`
refuses without `CU_KEYSTORE_PASS` and never touches a device. `make install`
and `make run` do, over adb.

`make web` injects `native-bluetooth.mjs` into the page before packaging and asserts exactly one
`app.mjs` tag, so the upstream `app.mjs` stays unpatched.

## Signing certificate

SHA-256 of the release certificate. Every release body repeats it next to the APK hashes.

    b60b1fe2eadd017099e095cb0c6186832a82624aae87f3e5672cc1301ee75985

A debug build signed with the local `~/.config/chameleon-app/release.jks` has a different
certificate; only the certificate above can update an installed release.

The digest above is still the dev key. Replace it with the offline release certificate's digest
after the first CI build (run `scripts/cert-sha256.sh` on the CI artefact) and keep it there.

## Release keystore

- Offline machine only: `keytool -genkeypair -keystore release.jks -alias chameleon -keyalg RSA
  -keysize 4096 -validity 10000`. Two encrypted backups plus a paper copy of the passphrase.
- CI secrets: `ANDROID_KEYSTORE_BASE64` (`base64 -w0 release.jks`), `KEYSTORE_PASS`, `KEY_ALIAS`.
  The workflow decodes into `$RUNNER_TEMP` and deletes it in an `always()` step.
- `VERSION_CODE` is `1000 + github.run_number`, `VERSION_NAME` is `<upstream>-app.<n>`.
- Losing the keystore means a different certificate and an uninstall/reinstall for every user.

## Shipping

| Channel | Offline build | Online build |
| --- | --- | --- |
| GitHub Releases | yes | yes |
| IzzyOnDroid | no | yes |
| F-Droid | no | yes (data merge request, needs reproducible builds) |

Every release body carries: tag, source link, both hashes, certificate SHA-256, firmware floor,
and the `CHANGELOG.md` section. IzzyOnDroid accepts self-signed APKs and a GitHub release; the
metadata lives in its tracker, so the release just has to stay installable and documented.

## Release identity

- Package id `dev.unleashed.webapp` and app name `Unleashed` are frozen. A package change means
  uninstall/reinstall for every installed user, so it is a release event, not a cleanup.
- Licence: GPLv3 (`LICENSE`, `NOTICE.md`). The release body carries the matching source tag and
  the build instructions; GPLv3 section 6 means source or a written offer for every binary.
- Shipping: GitHub Releases carries the offline and the online build. IzzyOnDroid and F-Droid
  get the online build only, because the `INTERNET` permission is visible in the store and
  revocable by the user.
- Firmware floor: builds refuse to run below the firmware that answers the `HELLO` contract.
  The release notes state the floor.
