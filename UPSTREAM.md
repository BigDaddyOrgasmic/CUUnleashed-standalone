# Upstream surface

## Remotes

`origin` is Forgejo and the mirror of record: push it first, always. `github` is the public
publish remote; branch commits land there only after a device pass. Releases are cut from tags on
GitHub: the firmware is built and device-tested locally and uploaded by `fw-release.sh`, the app
comes from CI on an `app-v*` tag, and CI refuses the pair unless both web archives match.

This repository is a fork of [SecLabz/ChameleonUnleashed](https://github.com/SecLabz/ChameleonUnleashed). The Android shell is additive: it lives in `software/android`, and the shim it needs is
injected at build time. Everything below is the complete list of files this branch changes outside
`software/android`, with the reason. `scripts/check-upstream-surface.sh` fails when a modified file
is missing here, so the list cannot rot.

When merging a newer upstream tag, re-apply each row instead of taking upstream's version.

## Upstream files

- `software/web/src/app.mjs` imports and refreshes the feature gate (3 lines).
- `software/web/public/index.html` carries the experimental-feature card and links both brand
  marks to `./index.html` instead of a directory URL the shell has to resolve.
- `software/web/public/update.html` uses relative asset URLs so it resolves under the app
  directory as well as at the server root.
- `software/web/src/ui/firmware-update.mjs` returns to the app through `document.baseURI`
  instead of the origin root.
- `software/web/public/style.css` styles that card.
- `software/web/src/ui/device-view.mjs` says "app window" when the native chooser is in use.
- `resource/tools/hosted_web.py` lists the shim in `FILES`, tolerates either hosted-only file being
  absent, and hashes the injected page.
- `resource/tools/build_web.py` emits the shim as its own bundle entry and skips it in firmware
  packing, like `ble-update.mjs`.
- `resource/tools/test_hosted_web.py` covers the hosted-only file matrix.
- `software/web/tests/bundle.test.mjs` expects the shim tag ahead of `app.mjs`.
- `software/web/tests/bluetooth.test.mjs` resolves the contract header from the tree or the pin.
- `software/web/tests/refresh.test.mjs` fakes `getPrimaryServices` for the discovery call.
- `README.md` presents the app and the permission rationale.
- `software/web/README.md` describes the injection and the mobile limitation.
- `docs/README.md` links the app page.
- `AGENTS.md` says not to re-import the shim into `app.mjs`.

## Files the fork added before the app work

These are changed here too, so they are listed to keep the check honest. They belong to the fork,
not to upstream, and survive a merge unchanged unless upstream adopts them.

- `ToDo.md` carries the release checklist.
- `.gitignore` carries the generated release body, certificate digest and build outputs.
- `software/web/src/runtime/native-bluetooth.mjs` self-installs behind the bridge guard.
- `software/web/src/runtime/online.mjs` reachability probe for the online build.
- `software/web/src/device/bluetooth.mjs` discovery call and error binding.
- `software/web/tests/native-bluetooth.test.mjs` covers the self-install.
- `firmware/application/src/rfid/reader/lf/lf_t55xx.h` command 3033 version 2: flag byte, old-key tail, factory keys.
- `firmware/application/src/rfid/reader/lf/lf_t55xx.c` unlocks a protected T55xx, blanks or sets block 7 per flag, maps every EM clock onto config bits 18..20 and retries a snapshot.
- `resource/tools/build_recovery.py` adds the catalogue origin to the recovery CSP connect-src.
- `resource/tools/test_lf_protocols.py` the T55xx programming checks moved to `test_t55xx_write.py`.
- `resource/tools/tests/t55xx_program.c` version 2 harness plus the password scenarios.
- `software/web/src/device/lf-program.mjs` speaks version 2 with a fallback warning on older firmware.
- `software/web/src/ui/lf-copy.mjs` password switch in the copy dialog.
- `software/web/src/recovery/dictionary.mjs` named dictionary store under `chameleon-dictionary-v2`.
- `software/web/tests/serve.py` allows the catalogue origin in the test CSP.
- `software/web/tests/lf-program.test.mjs` version 2 request and fallback expectations.
- `software/web/tests/dictionary.test.mjs` named dictionary store checks.
- `software/web/tests/browser/rfid-create.spec.mjs` password switch check in the copy flow.
- `software/web/tests/browser/device-settings.spec.mjs` dictionary catalogue check.
- `.github/workflows/on_push.yml` firmware builds on pushes only; release tags are built locally.
- `firmware/application/src/rfid/reader/lf/t55xx_radio.c` absolute T55xx frame at every bit rate, addressed block-0 detect.
- `firmware/application/src/rfid/reader/lf/t55xx_radio.h` detect counters, no frame clock.
- `firmware/application/src/rfid/nfctag/lf/protocols/t55xx_decode.c` rate is a bit cell in samples, full-range detect only.
- `firmware/application/src/rfid/nfctag/lf/protocols/t55xx_decode.h` drops the single-rate entry point.
- `resource/tools/tests/t55xx_radio_frame.c` absolute frame timing and detect retry assertions.
- `software/web/src/device/lf-reader.mjs` records the reported radio clock.
- `software/web/src/documents/workspace.mjs` accepts every T55xx clock.
- `software/web/tests/workspace.test.mjs` clock round-trip.
