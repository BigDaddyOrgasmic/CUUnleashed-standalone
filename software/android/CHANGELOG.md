# Android app changelog

## app-v2

- The page loads under the shell again when the URL is the origin root, a directory, or
  extensionless; a miss answers 404 with a body instead of ERR_INVALID_RESPONSE.
- Shell files are revalidated instead of cached for a year, so an app update is not masked.
- A path segment of `..` is still refused, but a dotted asset name such as `a..b.mjs` now resolves.
- Blob exports keep the download name from the content disposition instead of all landing as
  `export.bin`, and a failed write no longer leaves a pending MediaStore row.
- The firmware update page is packaged in the shell and gets the Bluetooth shim, so the
  `./update` link resolves even when the page script does not intercept the tap.

## app-v1

- First public build of the Unleashed shell: WebView host with a native BluetoothGatt bridge.
- Offline build with two Bluetooth permissions; online build adds INTERNET for the release list.
- Requires firmware that speaks the `HELLO` contract.
- Off-by-default experimental switch on the Device page; remembered tag keys start behind it.
