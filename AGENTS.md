# Chameleon Unleashed

Experimental GPLv3 firmware fork for the Chameleon Ultra (nRF52840, Arm GNU toolchain): C firmware
plus a Rust CLI, a browser app, an Android WebView shell and an MCP harness that drives the
device over USB. Upstream is `SecLabz/ChameleonUnleashed`; `origin` is the Forgejo mirror of record,
`github` the public publish remote (branch commits land there only after a device pass).

## Documentation and commit hygiene

- Do not commit session journals, test campaign reports, one-off measurements, or validation logs.
- Keep these results in Git-ignored `.cache/` files and summarize useful conclusions in the conversation.
- Update documentation only to explain necessary usage or maintenance procedures. Do not create new documents unless explicitly requested.
- Before every commit, review Markdown changes for reader value; remove descriptions of the work performed.
- Keep reproducible tests in the repository; keep their one-off results out of it.
- Do not wire the Bluetooth shim into `software/web/src/app.mjs`; the shell injects it as its own
  module and the shim self-installs behind the `ChameleonNative` guard.
- Every file changed outside `software/android` needs a row in `UPSTREAM.md` with the reason;
  `software/android/scripts/check-upstream-surface.sh` fails the build otherwise. Re-apply each row
  on an upstream merge instead of taking upstream's version.
- `.hermes/` (plans, comparisons) is local and never committed.

## Layout

`firmware/application` (app), `firmware/common`, `firmware/bootloader`, `software/rust` (CLI),
`software/web` (browser app), `software/android` (shell), `software/mcp` (USB harness),
`resource/tools` (build scripts and the C host-test harnesses), `ToDo.md` (release checklist and the
task backlog).

## Setup

`./dev` names every missing tool and exits. Firmware builds need `arm-none-eabi-gcc`, `nrfutil`
with `nrf5sdk-tools`, `mergehex`, `zip`, `zopfli`; on this host they are in
`/home/boi/.hermes/toolchains/bin` (put it on `PATH`, and use
`/home/boi/.hermes/toolchains/py/bin/python` for the test suites, it carries `cryptography`).
Web work: `cd software/web && npm ci`.

## Build, flash, serve

```sh
./dev build            # firmware + CDN ZIPs in firmware/objects/
./dev build --clean    # after a toolchain or compiler-option change
./dev build cli        # CLI only, software/target/release/chameleon
./dev flash [--full|--install-recovery] [--port /dev/ttyACM0]
./dev serve [usb|ble]  # http://127.0.0.1:8080, relays to 192.168.16.1
./dev build --dev      # also compiles the dev command group 1500-1510
```

The sandbox has no USB passthrough and no route to `192.168.16.1`: build and stage here, flash and
bench on the host. `firmware/build.sh` refuses without `.cache/web/assets/web_assets.h`, which
`./dev cdn` (or any `./dev build`) produces.

## Tests and checks

```sh
python3 -m unittest discover -s resource/tools -p 'test_*.py'   # firmware host tests (C, sanitizers)
node --test software/web/tests/*.test.mjs software/android/scripts/inject.test.mjs
cd software/web && npm run check && npx playwright test --project=chromium   # biome + tsc, browser specs
cd software/mcp
PYTHONPATH= uv pip install --python .venv/bin/python -e '.[test]'
.venv/bin/python -m pytest -m 'not hardware'
```

Nothing needs hardware; `-m hardware` tests and `test:hardware:ble` do.

Known reds on `feat/cu-mcp`, do not chase them as regressions: `bundle.test.mjs` and three
`dfu-bluetooth` timeouts. Both pass alone (the first once `.cache/web/assets/site` is built); they
only fail under full-suite load or against a stale site. `npm run check` is clean except one
formatter complaint in `software/web/tests/hardware/dev-sim.spec.mjs`. The `resource/tools` suite
carries a dozen pre-existing errors (missing esbuild/wasm bits and four import failures); compare
against a run on the base commit rather than expecting green.

Browser specs serve the *built* site from `.cache/web/assets/site`; editing `public/` or `src/` changes
nothing they see until `./dev cdn` (or a sync plus `software/android/scripts/inject.mjs`). Give every
run a fresh `CHAMELEON_WEB_TEST_PORT`; a reused port serves a stale bundle.

## Conventions

- C: 4-space indent (`.editorconfig`), roughly 100 columns, `#include` order is own header, system,
  then project.
- Web/mcp JavaScript and Python: biome enforces 110 columns and single quotes, ruff 100 for
  `software/mcp`. `npm run check` is the gate; run it on the files you touched.
- Commits are `type(scope): subject` (`feat(web):`, `fix(firmware):`, `test(mcp):`), one task per
  commit with its test file. `ToDo.md` section 10 lists the tasks in order with the exact commit
  message; tick the `- [x]` line in the same commit.
- `scripts/mcp-size-gate.sh` records a baseline and fails past +8 KiB flash or +1.5 KiB RAM after a
  dev build. Set `dev_sim("off")`, `dev_fault(0,0,0)` and `dev_ble_limit(0)` before a real-card pass.
- Release firmware is built and device-tested locally, never by CI; the tag is `v` + the version in
  `software/Cargo.toml`.
