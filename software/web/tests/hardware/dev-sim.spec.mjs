import { test, expect } from '@playwright/test';
import { build } from 'esbuild';
import { physicalChooser } from './chooser.mjs';

// The device answers from its NFC-A fixture, so this only proves the BLE path.
test('a simulated NFC-A tag reaches the app over Bluetooth', async ({ page, request }, testInfo) => {
  const device = await (await request.get('http://192.168.16.1/api/device')).json();
  test.skip(!device.dev, 'Dev firmware required');
  const bundled = await build({
    stdin: {
      resolveDir: process.cwd(),
      contents: `
        import { connectBluetooth } from './src/device/bluetooth.mjs';
        import { request, setDeviceTransport } from './src/device/transport.mjs';
        const bench = globalThis.bench = { request };
        document.querySelector('button').onclick = () => {
          bench.connecting = connectBluetooth().then((transport) => {
            setDeviceTransport(transport);
            return true;
          });
        };
      `
    },
    bundle: true, format: 'esm', write: false
  });
  await page.route('**/bench', (route) => route.fulfill({
    contentType: 'text/html',
    body: '<button>Connect</button><script type="module" src="./bench.mjs"></script>'
  }));
  await page.route('**/bench.mjs', (route) => route.fulfill({
    contentType: 'text/javascript', body: bundled.outputFiles[0].text
  }));
  const checkChooser = await physicalChooser(page);
  await page.goto('/bench');
  await page.getByRole('button', { name: 'Connect' }).click();
  await page.evaluate(() => globalThis.bench.connecting);
  const lease = await page.evaluate(async () => {
    const bytes = await globalThis.bench.request('/api/session', new Uint8Array());
    return JSON.parse(new TextDecoder().decode(bytes)).session;
  });
  try {
    const reply = await page.evaluate(async (id) => {
      const bytes = await globalThis.bench.request(`/api/command/2000?id=${id}`, new Uint8Array());
      return [...bytes];
    }, lease);
    expect(reply.slice(0, 2)).toEqual([0, 0]);
    expect(reply.slice(2, 6)).toEqual([4, 0xde, 0xad, 0xbe]);
    await page.screenshot({ path: testInfo.outputPath('dev-sim.png') });
  } finally {
    await page.evaluate((id) => globalThis.bench.request(`/api/end?id=${id}`, new Uint8Array()), lease);
  }
  checkChooser();
});
