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

`make web` injects `native-bluetooth.mjs` into the app and firmware update pages before
packaging and asserts exactly one page module tag, so the upstream `app.mjs` and `update.html`
stay unpatched.

## Upstream pin

`upstream.json` pins the upstream release plus the hashes of the two headers the contract suite
reads. `scripts/pin-upstream.py --latest` moves the pin and recomputes the hashes, `--tag` pins an
explicit release, and `scripts/fetch-upstream.sh` fetches and verifies the headers into
`.cache/upstream`. The `Upstream release check` workflow does this nightly and opens a PR; nothing
merges on its own. A bump is only complete once the matching change under `firmware/` is applied,
and the PR body says whether the tree still differs from the pin.

## Signing certificate

SHA-256 of the release certificate. Every release body repeats it next to the APK hashes.

    c0ae730b97024fa44ec6a66fac5be5f72d98fb9841bd083debbbcf137f83cd0b

A debug build signed with another keystore has a different certificate; only the certificate
above can update an installed release. `make apk` uses the release keystore above by default and
`scripts/check-apk.sh` fails when the signer differs from `signer.sha256`.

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
  uninstall/reinstall for every installed user, so it is a release event, not a cleanup. Both
  variants share the id on purpose: installing one replaces the other, and no channel offers the
  two side by side.
- Licence: GPLv3 (`LICENSE`, `NOTICE.md`). The release body carries the matching source tag and
  the build instructions; GPLv3 section 6 means source or a written offer for every binary.
- Shipping: GitHub Releases carries the offline and the online build. IzzyOnDroid and F-Droid
  get the online build only, because the `INTERNET` permission is visible in the store and
  revocable by the user.
- Firmware floor: builds refuse to run below the firmware that answers the `HELLO` contract.
  The release notes state the floor.
