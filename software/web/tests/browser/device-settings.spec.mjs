import { test, expect } from '@playwright/test';
import { readFile } from 'node:fs/promises';
import { CATALOGUE } from '../../src/recovery/catalogue.mjs';

test.beforeEach(async ({ page }) => {
  const frontend = process.env.CHAMELEON_WEB_TEST_FRONTEND_APP;
  if (frontend) {
    const body = await readFile(frontend);
    await page.route('**/app.mjs', (route) => route.fulfill({ body, contentType: 'text/javascript' }));
  }
});

test('the NFC web shortcut can be assigned to either press on either button', async ({ page, request }) => {
  await request.post('/test/reset');
  await page.goto('/#device');
  for (const [key, defaultAction] of [
    ['press_a', '1'],
    ['press_b', '2'],
    ['long_a', '3'],
    ['long_b', '4']
  ]) {
    const select = page.locator(`[data-setting="${key}"]`);
    await expect(select).toHaveValue(defaultAction);
    await select.selectOption({ label: 'Open Bluetooth web app' });
    await expect(select).toBeEnabled();
    await expect(select).toHaveValue('6');
    expect((await (await request.get('/api/device')).json()).settings[key]).toBe(6);
  }
});

test('a setting save invalidates an older pending device refresh', async ({ page, request }) => {
  await request.post('/test/reset');
  await page.goto('/#device');
  const animation = page.locator('[data-setting="animation"]');
  await expect(animation).toHaveValue('0');
  let release;
  let first = true;
  let observed;
  const waiting = new Promise((resolve) => {
    observed = resolve;
  });
  await page.route('**/api/device', async (route) => {
    const response = await route.fetch();
    if (first) {
      first = false;
      observed();
      await new Promise((resolve) => {
        release = resolve;
      });
    }
    await route.fulfill({ response });
  });
  await page.evaluate(() => {
    globalThis.settingsRenders = [];
    new MutationObserver(() => {
      globalThis.settingsRenders.push(document.querySelector('[data-setting="animation"]').value);
    }).observe(document.querySelector('#device-settings'), { childList: true });
  });
  try {
    await page.locator('#refresh-device').click();
    await waiting;
    await animation.selectOption('1');
    await expect(page.locator('#toast')).toContainText('Saved on the device.');
  } finally {
    release?.();
  }
  await expect.poll(() => page.evaluate(() => globalThis.settingsRenders.length)).toBeGreaterThan(0);
  await expect(animation).toHaveValue('1');
  await expect(animation).toBeEnabled();
  expect((await (await request.get('/api/device')).json()).settings.animation).toBe(1);
});

test('settings stay locked through a concurrent refresh and duplicate change events', async ({
  page,
  request
}) => {
  await request.post('/test/reset');
  await page.goto('/#device');
  const longPress = page.locator('[data-setting="long_ms"]');
  const animation = page.locator('[data-setting="animation"]');
  await expect(longPress).toHaveValue('1000');
  let release;
  let observed;
  const waiting = new Promise((resolve) => {
    observed = resolve;
  });
  let writes = 0;
  await page.route('**/api/settings', async (route) => {
    writes++;
    observed();
    await new Promise((resolve) => {
      release = resolve;
    });
    await route.continue();
  });
  try {
    await longPress.fill('1001');
    await longPress.dispatchEvent('change');
    await waiting;
    await expect(animation).toBeDisabled();
    await expect(longPress).toBeDisabled();
    await longPress.dispatchEvent('change');
    await page.locator('#refresh-device').click();
    await expect(longPress).toHaveValue('1000');
    await expect(animation).toBeDisabled();
    await expect(longPress).toBeDisabled();
  } finally {
    release?.();
  }
  await expect(longPress).toHaveValue('1001');
  await expect(longPress).toBeEnabled();
  await expect(animation).toBeEnabled();
  expect(writes).toBe(1);
  expect((await (await request.get('/api/device')).json()).settings.long_ms).toBe(1001);
});

test('development branding identifies its commit and fits narrow layouts', async ({ page, request }) => {
  await request.post('/test/reset');
  const revision = 'ebae77fd5f664c401ba0a0073f2f1a8662ec1839';
  const shell = (url) => url.pathname === '/';
  await page.route(shell, async (route) => {
    const response = await route.fetch();
    const body = (await response.text()).replace(
      '</head>',
      `<meta name="chameleon-development" content="${revision}">\n</head>`
    );
    await route.fulfill({ response, body });
  });
  for (const [width, brand] of [
    [320, page.locator('.app-header .brand')],
    [360, page.locator('.app-header .brand')],
    [390, page.locator('.app-header .brand')],
    [1280, page.locator('nav > .brand')]
  ]) {
    await page.setViewportSize({ width, height: 820 });
    await page.goto('/');
    await expect(page.locator('html')).toHaveAttribute('data-channel', 'development');
    await expect(brand.locator('.brand-channel')).toBeVisible();
    await expect(brand.locator('.channel-badge')).toHaveText('Dev');
    await expect(brand.locator('.brand-revision')).toHaveText('ebae77f');
    await expect(brand).toHaveAttribute('title', `Development build ${revision}`);
    if (width < 1000) {
      await expect(page.locator('#connection')).toContainText('87%');
      const brandBox = await brand.boundingBox();
      const connectionBox = await page.locator('#connection').boundingBox();
      expect(brandBox.x + brandBox.width).toBeLessThanOrEqual(connectionBox.x);
      expect(connectionBox.x + connectionBox.width).toBeLessThanOrEqual(width);
    }
  }
  await page.unroute(shell);
  await page.goto('/');
  await expect(page.locator('html')).not.toHaveAttribute('data-channel', /./);
  await expect(page.locator('nav > .brand .brand-channel')).toBeHidden();
});

test('the dictionary catalogue lists sources with counts and retries a failure', async ({
  page,
  request
}) => {
  await request.post('/test/reset');
  await page.goto('/#device');
  await page.locator('#feature-gate-toggle').click();

  const rows = page.locator('#dictionary-catalogue-list li');
  await expect(rows).toHaveCount(CATALOGUE.length);
  await expect(rows.first()).toContainText('Proxmark3 · MIFARE Classic');
  await expect(rows.first()).toContainText('Not downloaded');

  const dictionary = await readFile(new URL('../fixtures/mfc_default_keys.dic', import.meta.url));
  let fail = true;
  await page.route('**/mfc_default_keys.dic', (route) =>
    fail
      ? route.fulfill({
          status: 500,
          body: 'nope',
          headers: { 'Access-Control-Allow-Origin': '*' }
        })
      : route.fulfill({
          body: dictionary,
          contentType: 'text/plain',
          headers: { 'Access-Control-Allow-Origin': '*' }
        })
  );

  await rows.first().getByRole('button', { name: 'Download', exact: true }).click();
  await expect(rows.first()).toContainText('Download failed (500)');
  await expect(rows.first().getByRole('button', { name: 'Retry', exact: true })).toBeEnabled();

  fail = false;
  await rows.first().getByRole('button', { name: 'Retry', exact: true }).click();
  await expect(rows.first()).toContainText('2511 keys');
  await expect(page.locator('#dictionary-catalogue-status')).toContainText('2511 keys');

  const stored = await page.evaluate(() => ({
    named: JSON.parse(localStorage.getItem('chameleon-dictionary-v2')),
    personal: localStorage.getItem('chameleon-dictionary-v1')
  }));
  expect(stored.named[0].keys).toHaveLength(2511);
  expect(stored.personal.split('\n')).toContain('A0A1A2A3A4A5');
});

test('the catalogue stays hidden while the experimental switch is off', async ({ page, request }) => {
  await request.post('/test/reset');
  await page.goto('/#device');

  await expect(page.locator('#dictionary-catalogue')).toBeHidden();
  await expect(page.locator('#feature-gate-toggle')).toBeVisible();
});

test('the password scan row lives behind the experimental switch and persists', async ({
  page,
  request
}) => {
  await request.post('/test/reset');
  await page.goto('/#device');

  await expect(page.locator('#lf-password-scan-row')).toBeHidden();
  await page.locator('#feature-gate-toggle').click();
  await expect(page.locator('#lf-password-scan-row')).toBeVisible();
  await page.locator('#lf-password-scan').check();

  await page.reload();
  await page.goto('/#device');
  await expect(page.locator('#lf-password-scan')).toBeChecked();

  // The gate off hides the row and parks the preference, on brings it back.
  await page.locator('#feature-gate-toggle').click();
  await expect(page.locator('#lf-password-scan-row')).toBeHidden();
  await page.locator('#feature-gate-toggle').click();
  await expect(page.locator('#lf-password-scan')).toBeChecked();
});
