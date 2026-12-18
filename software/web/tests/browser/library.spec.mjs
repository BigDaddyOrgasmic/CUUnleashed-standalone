import { test, expect } from '@playwright/test';
import { readFile } from 'node:fs/promises';
import { RESOURCE_BASE } from '../../../../.cache/web/assets/modules/runtime/assets.mjs';

let errors;

// Clearing rows works whether or not the app already holds the database open,
// so the specs stay independent without a reload race.
async function clearLibrary(page) {
  await page.evaluate(
    () =>
      new Promise((resolve, reject) => {
        const request = indexedDB.open('chameleon-library', 1);
        request.onupgradeneeded = () => {
          request.result.createObjectStore('cards', { keyPath: 'id' }).createIndex('folder', 'folderId');
        };
        request.onerror = () => reject(request.error);
        request.onsuccess = () => {
          const db = request.result;
          const transaction = db.transaction('cards', 'readwrite');
          transaction.objectStore('cards').clear();
          transaction.oncomplete = () => {
            db.close();
            resolve(null);
          };
          transaction.onerror = () => reject(transaction.error);
        };
      })
  );
}

test.beforeEach(async ({ page }) => {
  await page.route(RESOURCE_BASE + '**', async (route) => {
    const path = route.request().url().slice(RESOURCE_BASE.length);
    await route.fulfill({
      body: await readFile(new URL('../../../../.cache/web/cdn/' + path, import.meta.url)),
      contentType: 'application/octet-stream',
      headers: { 'Access-Control-Allow-Origin': '*' }
    });
  });
  await page.goto('/#library');
  await clearLibrary(page);
  errors = [];
  page.on('pageerror', (error) => errors.push(error.message));
  await page.reload();
});

test.afterEach(() => expect(errors).toEqual([]));

async function blankClassic(page) {
  await page.locator('nav [data-view-target="studio"]').click();
  await page.locator('#studio-new').click();
  if (!(await page.locator('[data-create="1000"]').count())) {
    await page.locator('#create-all summary').click();
  }
  await page.locator('[data-create="1000"]').click();
  await expect(page.locator('#studio-document')).toBeVisible();
}

async function save(page, name) {
  await page.locator('#save-library').click();
  const dialog = page.getByRole('dialog', { name: 'Save to library', exact: true });
  await dialog.getByRole('textbox').fill(name);
  await dialog.getByRole('button', { name: 'Save', exact: true }).click();
  await expect(page.locator('#toast')).toHaveText(`Saved “${name}” to the library`);
}

test('the library opens empty and says where cards come from', async ({ page }) => {
  await expect(page.getByRole('heading', { name: 'Library', exact: true })).toBeVisible();
  await expect(page.locator('#library-empty')).toContainText('No saved cards');
  await expect(page.locator('#library-empty')).toContainText('Save a Studio document');
  await expect(page.locator('#library-list li')).toHaveCount(0);
});

test('the sidebar reaches the library from another view', async ({ page }) => {
  await page.locator('nav [data-view-target="studio"]').click();
  await expect(page.getByRole('heading', { name: 'Studio', exact: true })).toBeVisible();

  await page.locator('nav [data-view-target="library"]').click();

  await expect(page).toHaveURL(/#library$/);
  await expect(page.locator('[data-view-target="library"]')).toHaveAttribute('aria-current', 'page');
  await expect(page.getByRole('heading', { name: 'Library', exact: true })).toBeVisible();
});

test('the open Studio document saves under a typed name', async ({ page }) => {
  await blankClassic(page);
  await save(page, 'Front door');

  await page.locator('nav [data-view-target="library"]').click();
  await expect(page.locator('#library-list strong')).toHaveText('Front door');
  await expect(page.locator('#library-list small')).toHaveText('MIFARE Classic');
  await expect(page.locator('#library-status')).toHaveText('1 saved card');
});

test('a blank name keeps the dialog open until it is fixed', async ({ page }) => {
  await blankClassic(page);

  await page.locator('#save-library').click();
  const dialog = page.getByRole('dialog', { name: 'Save to library', exact: true });
  await dialog.getByRole('textbox').fill('  ');

  await expect(dialog.getByRole('button', { name: 'Save', exact: true })).toBeDisabled();
  await expect(dialog).toContainText('Enter a name');
  await expect(page.locator('#library-list li')).toHaveCount(0);
});

test('a saved card opens in Studio from the library', async ({ page }) => {
  await blankClassic(page);
  await save(page, 'Front door');
  await page.locator('nav [data-view-target="library"]').click();

  await page.getByRole('button', { name: /Front door/ }).click();

  await expect(page.locator('#studio-document')).toBeVisible();
  await expect(page.locator('#studio-name')).toHaveText('Front door');
  await expect(page.locator('#status')).toHaveText(
    'Opened “Front door” from the library · device slots are unchanged'
  );
  await expect(page.locator('#save-library')).toBeEnabled();
});

test('a dirty document asks before a saved card replaces it', async ({ page }) => {
  await blankClassic(page);
  await save(page, 'Front door');
  await page.locator('#rename').click();
  const rename = page.getByRole('dialog', { name: 'Rename document', exact: true });
  await rename.getByRole('textbox').fill('Edited copy');
  await rename.getByRole('button', { name: 'Rename', exact: true }).click();
  await expect(page.locator('#studio-name')).toHaveText('Edited copy');

  await page.locator('nav [data-view-target="library"]').click();
  await page.getByRole('button', { name: /Front door/ }).click();
  const prompt = page.getByRole('dialog', { name: 'Replace the open document?', exact: true });
  await prompt.getByRole('button', { name: 'Cancel', exact: true }).click();
  await expect(page.locator('#studio-name')).toHaveText('Edited copy');

  await page.getByRole('button', { name: /Front door/ }).click();
  await prompt.getByRole('button', { name: 'Replace', exact: true }).click();
  await expect(page.locator('#studio-name')).toHaveText('Front door');
  await expect(page.locator('#status')).toHaveText(
    'Opened “Front door” from the library · device slots are unchanged'
  );
});
