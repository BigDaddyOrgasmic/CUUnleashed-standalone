# Upstream surface

## Remotes

`origin` is Forgejo and the mirror of record: push it first, always. `github` is the private
publish remote; branch commits land there only after a device pass, and the repository opens with
the first tagged release.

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
