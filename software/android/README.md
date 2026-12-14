# Unleashed Android shell

The web app runs unchanged in a WebView, and a native `BluetoothGatt` bridge stands in
for Web Bluetooth (Android WebView has none, and Chromium's GATT path stalls on repeated
connects). `software/web/src/runtime/native-bluetooth.mjs` installs a Web Bluetooth subset
when `window.ChameleonNative` exists; in a desktop browser the same bundle keeps the real
`navigator.bluetooth`, and on iOS Bluefy keeps working.

## Build

```sh
./scripts/install-sdk.sh                  # JDK 21, SDK platform 35, build-tools 36.0.0
cd ../.. && ./dev cdn                     # rebuild .cache/web after any change in software/web
cd software/android
export CU_KEYSTORE_PASS=...               # first `make apk` creates ~/.config/chameleon-app/release.jks
make apk                                  # dist/unleashed-web.apk
adb install -r dist/unleashed-web.apk
```

`make apk` refuses without `CU_KEYSTORE_PASS` and never touches a device. `make install`
and `make run` do, over adb.
