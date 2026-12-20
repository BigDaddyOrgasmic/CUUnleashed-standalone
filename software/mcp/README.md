# cu-mcp

An MCP server that drives a Chameleon Ultra over USB for agent work. It speaks the
device's own frame protocol and wraps each high-level call in the same web-service
envelope the Bluetooth app uses, so a test exercises the production service without
a browser or a phone.

## Install

```sh
cd software/mcp
python3 -m venv .venv
PYTHONPATH= .venv/bin/pip install -e '.[test]'
```

`PYTHONPATH=` matters on a host that exports a system site-packages: the gateway's
Python would otherwise shadow the venv.

Register it once with absolute paths, because the gateway spawns the binary itself:

```sh
hermes mcp add cu \
  --command "$PWD/.venv/bin/cu-mcp" \
  --env CU_MCP_PORT=/dev/serial/by-id/usb-Proxgrind_ChameleonUltra:_hw_v1__fw_v514_D568AE5533CD-if02 \
  CU_MCP_IDLE_DISCONNECT_S=60
hermes mcp test cu
```

Browsers for `web_*` tools: `node_modules/.bin/playwright install chromium` in
`software/web`. The tools fail with the executable path when it is missing.

## Two sources, one owner

The firmware lets one source hold a session. A phone or browser page using
Bluetooth and the MCP cannot both own the device: `session_end` and
`device_disconnect` release it, and the idle watchdog releases it after
`CU_MCP_IDLE_DISCONNECT_S` seconds without a call. A 409 from a tool means the
other source still holds it; a busy port names the holder PIDs.

## Safety

- `CU_MCP_READ_ONLY=1` refuses every tool that changes the device except connect,
  disconnect, session end and browser close.
- `DEST` tools (flash, slot restore/clear, bootloader, web servers) need
  `confirm=true`.
- Slot writes first copy the current image to `.cache/mcp/backups/` and return the
  path; a call is only a success once the journal line and the backup exist.
- Every call lands in `.cache/mcp/journal.jsonl`. `.cache` stays out of git.

## Dev build

Dev tools (`dev_*`) only exist on a build made with `PROJECT_CU_DEV`:

```sh
./dev build --dev      # or ./dev flash --dev
```

Check `device_status.dev` before using them. The release build ignores commands
1500-1510 and the whole group compiles out, so a released device is unaffected.

If `./dev flash` fails after the device has entered DFU it stays in the bootloader
(`by-id` shows `fw_v256`): just run the same command again, it flashes from DFU.

Set `dev_sim("off")`, `dev_fault(0, 0, 0)` and `dev_ble_limit(0)` before a
real-card pass. The simulated families answer the reader commands from a canned
fixture and would mask a missing tag.

## Checks

`PYTHONPATH= .venv/bin/pytest -q -m "not hardware"` is the unit suite.
`PYTHONPATH= .venv/bin/python tests/hardware_smoke.py` drives a flashed dev build
through the client (sim card, hello, a dropped reply, recovery).
`PYTHONPATH= .venv/bin/python tests/hardware_browser.py` serves the site and proves
the device view connects over USB. Both need the device attached and the port free.

## Rollback

```sh
software/target/release/chameleon flash .cache/mcp/app-v2.2.0-fwtest.zip --yes --port /dev/ttyACM0
hermes mcp remove cu
```

The release firmware ignores the dev commands. Restore a slot from the backup path
its last write returned.
