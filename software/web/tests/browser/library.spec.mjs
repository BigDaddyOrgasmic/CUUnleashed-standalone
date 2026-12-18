import { test, expect } from '@playwright/test';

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
  await page.goto('/#library');
  await clearLibrary(page);
  errors = [];
  page.on('pageerror', (error) => errors.push(error.message));
  await page.reload();
});

test.afterEach(() => expect(errors).toEqual([]));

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
