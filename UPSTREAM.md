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
- `firmware/application/src/services/control.h` adds `API_SOURCE_USB`.
- `firmware/application/src/services/control.c` accepts the USB source, logs session lifecycle and hosts the dev hooks.
- `firmware/application/src/net/ble_api.h` takes a source parameter for the web envelope.
- `firmware/application/src/net/ble_api.c` routes web-envelope events back to their transport.
- `firmware/application/src/app_cmd.c` answers 1090 over USB and registers the dev commands.
- `firmware/application/src/app_cmd.h` exports the frame emitter used by the event poll.
- `firmware/application/src/app_main.c` exports the button-function wrapper.
- `firmware/application/src/usb_main.c` ends the USB session on unplug.
- `firmware/application/src/utils/dataframe.c` exports the LRC helper.
- `firmware/application/src/utils/dataframe.h` declares the LRC helper.
- `firmware/application/src/data_cmd.h` carries the dev command numbers.
- `firmware/application/src/rfid/reader/hf/hf_sniff.c` takes a capacity for the batch copy and a web lease may poll it.
- `firmware/application/src/rfid/reader/hf/hf_sniff.h` carries that capacity parameter.
- `firmware/application/src/services/device_api.c` reports the dev build in the device JSON.
- `firmware/application/Makefile` adds the `CU_DEV` define and halves the static heap to 4 KB.
- `dev` adds the `--dev` build/flash switch.
- `resource/tools/native_test.py` takes include paths.
- `resource/tools/tests/nfca_sniff.c` passes the batch buffer size to the sniff command.
- `resource/tools/tests/web_api.c` defines `PROJECT_CU_DEV` and stubs the dev hooks.
- `resource/tools/tests/mifare_session.c` stubs the dev dispatcher hooks.
- `resource/tools/tests/transport_lifecycle.c` extracts `auto_response_data` for the fault hook.
- `resource/tools/test_mifare_capture.py` compiles its fixtures with `PROJECT_CU_DEV`.
- `software/README.md` links the MCP usage doc.
- `UPSTREAM.md` carries these rows.
- `docs/releases.md` points the app links at the public Pages site.
- `docs/web-updates.md` points the app links at the public Pages site.
- `firmware/application/application.ld` carries the extra FDS page and its flash bounds.
- `firmware/application/src/sdk_config.h` sizes the FDS area for that page.
- `firmware/bootloader/src/sdk_config.h` sizes the DFU app area for the shrunken FDS.
- `firmware/bootloader/version.json` bumps the bootloader for the resized app area.
- `firmware/common/web_update.h` keeps the update bounds in step with the FDS layout.
- `resource/tools/serve_web.py` accepts a password plan and hardens the hex fields.
- `resource/tools/test_web_contracts.py` pins the password flag, the connect-src quoting and the update bounds.
- `resource/tools/web_update.py` matches the resized FDS area.
- `software/web/src/ui/lf-chip.mjs` points at the password option from an unidentified chip.
- `software/web/tests/browser/studio.spec.mjs` covers that password option.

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
