# ToDo, official release readiness

The shell works on the target phone. This list is what stands between that and something a
stranger can install from a GitHub release without trusting a random APK. Ordered by what
blocks a release.

Current state: `software/android` (WebView shell, `BluetoothGatt` bridge), the page shim
(`software/web/src/runtime/native-bluetooth.mjs`), online gating (`online.mjs`, `NETWORK=1`
manifest variant), 9 + 6 + 30 node tests, and a signed APK built by a Makefile. Verified on
GrapheneOS for first connect, connect-before-wake and force-close reconnect.

## 1. Legal and provenance (blocking)

- [x] Licence the shell. The web app and firmware are GPLv3, and the APK bundles the web app,
      so ship `software/android/LICENSE` (GPLv3) and note the licence in `README`.
- [x] Keep the source offer honest: the release body links the exact tag and the build
      instructions. GPLv3 section 6 for a sideloaded binary means source or a written offer.
- [x] Third-party notices: the packaged CDN already carries `LICENSE` and `docs/licenses`
      under `core/`, `hardnested/` and `tables/`. Verify they survive `prepare_hosted_web`
      and ship a `NOTICE.md` that names the firmware fork, the web app and the MIFARE
      dictionaries.
- [x] App identity: `dev.unleashed.webapp` is fixed now. Changing it later means
      uninstall/reinstall for every user. Decide and freeze it.
- [x] Trademark wording: "Chameleon Ultra" belongs to the hardware lineage. Keep the app name
      generic ("Unleashed") and state non-affiliation in `README`.

## 2. Repackaging the web app with the least upstream ownership

The goal is to track upstream without carrying a fork of their UI. Three routes, in
increasing intrusion:

**A. Fetch the release bundle and inject at build time (recommended).**
Take the `-firmware-resources` asset for a pinned tag, run upstream's own
`resource/tools/prepare_hosted_web.py`, then inject into `app/index.html`:

```html
<script type="module" src="./native-bluetooth.mjs"></script>
```

before the `app.mjs` tag, and copy `native-bluetooth.mjs` and `online.mjs` beside it. Move
`installNativeBluetooth()` out of `app.mjs` into the shim module as a self-install guarded by
`globalThis.ChameleonNative`, so the `app.mjs` patch disappears. Our additions stay in their
own files and the only touched upstream artefact is a generated HTML file.

- [x] Add `scripts/inject.mjs` (one pass, idempotent, asserts exactly one `app.mjs` tag).
- [x] Drop the `software/web/src/app.mjs` patch once injection is in place.
- [ ] Keep two residual source patches only if injection cannot cover them: the firmware
      release-list gate (`ui/firmware-update.mjs`) and the Offline page hide
      (`ui/offline.mjs`). Both can move to an injected runtime module that wraps the update
      form and listens for DOM insertion. Track as a spike.

**B. Point the WebView at the self-hosted bundle.**
Load `https://cu.737478.xyz/app/` and inject. Needs `INTERNET`, couples every launch to a
live host, and the shim still has to land before the page script, which a WebView injection
cannot guarantee without an HTML stage. Keep as the fallback, not the default.

**C. In-tree fork plus patch series (current).**
Full control, heaviest rebase cost. Only worth it while the UI gates above still need source.

## 3. Upstream tracking and compatibility

- [x] `upstream.json` with `tag`, `assets[].sha256` and the firmware API version.
- [x] `scripts/fetch-upstream.sh`: download the pinned tag's resources, verify sha256, refuse
      a dirty tree.
- [x] Nightly workflow: check `SecLabz/ChameleonUnleashed` releases, open a PR that bumps
      `upstream.json` and the version, run the gates, and nowhere auto-merge.
- [x] Contract gate: `software/web/tests/bluetooth.test.mjs` compares `BLE_API`/`DATA_CMD`
      against `firmware/application/src/net/ble_api.h`. When building from a release zip only,
      fetch or vendor that header, and fail the sync on any drift.
- [x] Keep the shim inert without `ChameleonNative`, so the same bundle still works in a
      browser and in Bluefy.
- [x] Support floor: refuse to install updates below the firmware that speaks the HELLO
      contract, and say so in the release notes.

## 4. CI

- [x] `build.yml` on `ubuntu-24.04`, `permissions: {contents: write}`, triggered by
      `push: tags: app-v*` and `workflow_dispatch`.
- [x] Steps: checkout, Temurin 21, `android-actions/setup-android`,
      `sdkmanager "platforms;android-35" "build-tools;36.0.0"`, rustup + `wasm32` + zopfli,
      then `./dev cdn` and `make apk` for both `NETWORK` values.
- [x] Gates in CI: the node suites, `aapt2 dump permissions` (offline variant must show no
      `INTERNET`), APK size budget, `apksigner verify`, `versionCode` strictly increasing.
- [x] Upload `unleashed-web.apk`, `unleashed-web-online.apk`, `SHA256SUMS`, the mapping of
      hashes to commits, and the matching `cdn` zip.
- [x] Pin the build-tools and the Rust toolchain in the workflow, not `latest`.
- [x] Cache `~/.cargo`, `software/web/node_modules` and the SDK to keep a run under ten
      minutes.
- [x] Firmware releases are built locally, never by CI. Remove the `v*` tag path from `on_push.yml`
      (firmware pipeline + `create_release`), keep the push build as a smoke test, and create the
      release locally with `fw-release.sh`. The app still ships from CI on `app-v*`; a firmware
      release is refused unless the app run of the same commit produced an identical web archive.

## 5. Signing

- [ ] Release keystore offline, 4096-bit RSA, 10000 days, two encrypted backups plus a paper
      copy of the passphrase. The existing `~/.config/chameleon-app/release.jks` is dev-tier.
- [x] CI secrets: `ANDROID_KEYSTORE_BASE64`, `KEYSTORE_PASS`, `KEY_ALIAS`. Decode into
      `$RUNNER_TEMP`, delete in `always()`.
- [x] `versionCode` = `1000 + github.run_number`, `versionName` = `<upstream>-app.<n>`.
- [x] Publish the signing certificate SHA-256 in `README` and in every release body, next to
      each APK hash.
- [x] Decide one package id per channel. The offline and online builds currently share
      `dev.unleashed.webapp`, so they overwrite each other cleanly, which is what we want on
      a phone but not for two store listings.

## 6. Distribution

- [x] GitHub Releases is the baseline: tag, notes, both APKs, hashes.
- [x] IzzyOnDroid: accepts self-signed APKs and GitHub releases, cheapest route to a repo
      users can add in an F-Droid client.
- [ ] F-Droid: needs reproducible builds and a data merge request. The web bundle and the
      hardnested table make byte-reproducibility work; budget for it.
- [x] Which variant ships where: stores get the online build (permission is visible and
      revocable), GitHub offers both. Write it down.
- [ ] Optional update check in the online build against the GitHub releases API, with a
      dismissible prompt and no auto-download.

## 7. Hardening

- [x] `setWebContentsDebuggingEnabled` only on debug builds.
- [x] `allowBackup=false`, or a documented backup rule (settings only, no credentials).
- [x] Keep `usesCleartextTraffic=false`, the per-page CSP and the reserved asset origin.
- [x] Only `MainActivity` exported; no deep links until there is a reason.
- [x] `aapt2 dump badging` gate: the offline APK must stay at two permissions.
- [x] Package `update.html` (and `update.css`) or drop the `./update` link. The tap is
      intercepted by the in-page flow, so nothing is broken today, but the page is unreachable
      from the shell if it ever is, and the file already resolves on the firmware server.
- [x] `Downloads.nameFrom()` always returns `export.bin`: carry the real name from the
      `a[download]` attribute. `Downloads.save()` also returns false after a successful
      `insert()` when `openOutputStream()` yields null, leaving a pending MediaStore row;
      delete the row on that path too.
- [x] `AssetServer.candidates()` rejects any path containing `..`, so an asset named
      `a..b.mjs` would 404. Match on the segment, not the substring.

## 8. Docs

- [x] `README`: screenshots, install (adb and file manager), why WebView instead of Web
      Bluetooth, permission rationale, hash verification, firmware compatibility, build.
- [x] `CHANGELOG.md` per release, and the release body generated from it.
- [x] `software/android/README.md` stays the build doc; link it rather than duplicating.
- [x] State the known limitation plainly: the browser path still stalls on Chromium/Android,
      the shell exists because of it.

## 9. Before the first public release

- [ ] Finish the device matrix: 5 force-stop reconnects, 3 Ultra restarts, 2 Bluetooth
      toggles, export to Downloads, DFU over BLE, online catalogue download.
- [ ] Run the matrix on a second phone if one is available.
- [ ] Decide whether to offer the shell upstream as a PR. It is additive and useful there.
- [ ] Tag `app-v1`, build in CI, install the CI artefact (not a local build) and rerun the
      first three matrix rows.

## 10. Feature ports from the GUI comparison

Backlog from the local comparison in `.hermes/compare/web-vs-gui-features.md` (not committed,
copy it with the checkout). Only verdict `do` rows are listed: `F01`-`F13`, `F14` and the merge
rows `S05` and `S11`; `maybe`/`skip` rows stay in the doc. Each task is one session and one commit:
failing test first, then the code, then the checks, then the commit named in the task. Do not
combine tasks or reorder within a feature. `F`/`S` points at the comparison row for the rating
and its file evidence.

### F01 · Card library

- [x] G01 F01 · Card record model and validation. Test first: `software/web/tests/library-model.test.mjs`. Files: `software/web/src/library/model.mjs`. Done when: `node --test software/web/tests/library-model.test.mjs` passes with a snapshot round-trip, a blank name, an unknown family and a version mismatch. Commit: `feat(web): model saved library cards`.
- [x] G02 F01 · IndexedDB store for cards. Test first: `software/web/tests/library-store.test.mjs` over an in-memory IDB fake. Files: `software/web/src/library/store.mjs`. Done when: put, get, list and delete pass and a folder index exists. Commit: `feat(web): persist the card library in IndexedDB`.
- [x] G03 F01 · Empty library view and sidebar entry. Test first: `software/web/tests/browser/library.spec.mjs`. Files: `software/web/public/index.html`, `software/web/src/ui/library.mjs`, `software/web/public/style.css`, `software/web/src/app.mjs`. Done when: the spec opens the view and finds the empty state. Commit: `feat(web): add the library view`.
- [x] G04 F01 · Save the open Studio document to the library. Test first: extend `software/web/tests/browser/library.spec.mjs`. Files: `software/web/src/ui/library.mjs`, `software/web/src/app.mjs`. Done when: saving stores one card under the typed name and the toast names it. Commit: `feat(web): save a Studio document to the library`.
- [x] G05 F01 · Open a saved card in Studio. Test first: extend `software/web/tests/browser/library.spec.mjs`. Files: `software/web/src/ui/library.mjs`, `software/web/src/app.mjs`. Done when: a click loads the card and a dirty document prompts before replacing. Commit: `feat(web): open a library card in Studio`.

### F02 · Dictionary catalogue

- [x] G09 F02 · Catalogue entry validation. Test first: `software/web/tests/catalogue.test.mjs`. Files: `software/web/src/recovery/catalogue.mjs`. Done when: a bad hash and a short file are rejected and a good entry parses. Commit: `feat(web): validate dictionary catalogue entries`.
- [x] G10 F02 · Download a dictionary into a named entry. Test first: extend `software/web/tests/dictionary.test.mjs`. Files: `software/web/src/recovery/catalogue.mjs`, `software/web/src/recovery/dictionary.mjs`. Done when: keys are deduped and persisted under `chameleon-dictionary-v2`. Commit: `feat(web): download catalogue dictionaries`.
- [x] G11 F02 · Dictionary list with counts and retry. Test first: extend `software/web/tests/browser/device-settings.spec.mjs`. Files: `software/web/src/ui/device-view.mjs`, `software/web/public/index.html`. Done when: the list shows counts and a failed download offers Retry. Commit: `feat(web): pick dictionaries from the catalogue`.

### F03 · T55xx password opt-in

- [x] G12 F03 · Firmware password flag and old-key tail. Test first: `resource/tools/test_t55xx_write.py`. Files: `firmware/application/src/rfid/reader/lf/lf_t55xx.h`, `firmware/application/src/rfid/reader/lf/lf_t55xx.c`. Bump `LF_T55XX_VERSION` to 2, accept flags `0x01` (no password) and `0x02` (set), and parse the old-key tail. Done when: `python3 -m unittest discover -s resource/tools -p 'test_t55xx_*.py' -v` passes. Commit: `feat(firmware): make the T55xx password opt-in`.
- [x] G13 F03 · Try known passwords and leave block 7 blank. Test first: extend `resource/tools/test_t55xx_write.py`. Files: `firmware/application/src/rfid/reader/lf/lf_t55xx.c`. Try `20206666`, `51243648`, `19920427` and every supplied old key; write no password when the flag says none. Done when: the test covers an old-key accept and a blank block 7. Commit: `feat(firmware): try known T55xx passwords on write`.
- [x] G14 F03 · Web request builder and version gate. Test first: extend `software/web/tests/lf-program.test.mjs`. Files: `software/web/src/device/lf-program.mjs`. Done when: requests carry the flags on version 2 and fall back with a warning on version 1. Commit: `feat(web): speak the T55xx password flag protocol`.
- [x] G15 F03 · Password switch in the copy flow. Test first: extend `software/web/tests/browser/studio.spec.mjs`. Files: `software/web/src/ui/lf-copy.mjs`. Done when: the switch reveals the field and an empty value is refused. Commit: `feat(web): offer the T55xx password switch`.

### F14 · T55xx bit-rate handling

- [x] G16 F14 · Decode at the tag's own rate only. Test first: `resource/tools/test_lf_protocols.py`. Files: the decoder pair. Done when `python3 -m unittest test_lf_protocols.T55xxDecoder` passes. Commit: `fix(firmware): decode a T55xx at its own rate only`.
- [x] G17 F14 · Send the frame at absolute field timing. Test first: `resource/tools/tests/t55xx_radio_frame.c`. Files: `t55xx_radio.c/h`, `lf_t55xx.c`. Done when the frame test asserts the raw delays and the detect retry. Commit: `fix(firmware): send the T55xx frame at absolute field timing`.
- [x] G18 F14 · Keep every EM bit rate in the plan. Test first: `resource/tools/tests/t55xx_program.c`. Files: `lf_t55xx.c`. Done when the EM clock scenarios pass. Commit: `feat(firmware): keep every EM bit rate in the plan`.
- [x] G19 F14 · Web keeps the reported rate. Test first: `software/web/tests/workspace.test.mjs`, `lf-program.test.mjs`. Files: `workspace.mjs`, `lf-reader.mjs`. Done when both files pass and `npm run check` is clean. Commit: `feat(web): keep the T55xx radio rate a scan reports`.
- [x] G20 F14 · Bench the rate matrix on a blank RF/32 tag.

## 11. Later

- [ ] Review the public README, `AGENTS.md` and the file set before a release: the whole branch
      went to GitHub unreviewed, host paths included. `AGENTS.md` and the size gate are portable
      now, the rest is unread.
- [ ] Give `dev_sim` a canned Classic 1K image. It only fakes the scan families, so the app finds
      the simulated card (correct UID/ATQA/SAK) and the Studio read then ends in "Card not found".
      Needs auth and block-read answers in the fixture.
- [ ] Device-side JSON-RPC at 1510 (plan Phase 7): flat-object tokenizer, `tools/list` +
      `tools/call`, stdio shim `cu-device-mcp`. `dev_mcp` answers `NOT_IMPLEMENTED` until then.
- [ ] Stuck API state after an RF-only boot. `POST /api/session` answers 409 while `/api/status`
      reports `busy:false`, so every HTTP client is locked out and only a frame-path bootloader
      entry still works: `rf_only_boot` (set on an NFC-field reset, `ble_main.c`) makes
      `api_execute()` refuse non-read-only calls and the frame path answer `STATUS_BUSY` for
      everything but metadata. Needs a full restart, or a recovery the API can trigger itself.
- [ ] Rename the public repo before opening it: `cu-unleashed` reads like the firmware fork, not
      like an app. `CUUnleashed-standalone` or similar; a GitHub rename plus a remote update.
- [ ] Decide the GitHub publishing scope. Everything tracked under `software/android` is source,
      build or gate today and CI runs the gates, so a leaner GitHub needs a decision about whether
      that repository builds the whole fork or only the shell, not a file-by-file trim.
- [ ] Un-gate remembered tag keys once a real function sits behind the experimental switch. The
      switch exists to prove the mechanism today; remembered keys are not experimental in spirit.
- [ ] Gradle/AGP conversion for IDE contributors.
- [ ] A `versionCode`-aware in-app updater for the online build.
- [ ] Localisation of the shell strings.
- [ ] Tag detector. Sweep both bands, identify the family without writing or changing the active
      slot, and signal it on the CU (LED colour or pattern per family: Classic, Type 2, DESFire,
      ISO15693, NFC-B, EM410x, HID Prox, ioProx, Viking, Jablotron, T55xx) and in the web app. Same
      idea as the Flipper Zero tag detector apps. Purpose: an unknown source tag can be classified
      before a slot type is picked, instead of guessing from a clone blink. Reuse the existing
      `hf search` and `lf search` probes and the 14A SAK/ATQA report; an optional new
      `SettingsButtonTagDetect` action would make it usable without a phone.

## 12. Form field hardening

- [ ] Constrain hex fields to their character set and exact length while typing, not only on
      submit: filter input in `lf-password`, `lf-old-password` and the other `dialog-input` hex
      fields, and keep paste friendly (clean before truncating, never rely on `maxLength` alone).
- [ ] No placeholder text inside the password fields; put the format and the **clear** path in the
      label hint instead ("switch off writes block 7 blank"), so a cleared field is not mistaken for
      a missing value.
- [ ] Stop browser caching of the dev server: `./dev serve` already sends `Cache-Control: no-store`
      plus `Clear-Site-Data` on the document, but a stale bundle across restarts still bit. Give the
      dev page a per-start revision query on `app.mjs` (or a fresh port automatically) so a fix is
      never masked by the cache.
