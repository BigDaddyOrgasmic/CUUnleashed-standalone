import assert from 'node:assert/strict';
import test from 'node:test';
import { createCard } from '../src/library/model.mjs';
import { deleteCard, getCard, listCards, openLibrary, putCard } from '../src/library/store.mjs';
import { memoryIndexedDB } from './fake-indexeddb.mjs';

const snapshot = JSON.stringify({
  version: 1,
  document: { kind: 'classic', name: 'Blue fob', card: { uid: [1, 2, 3, 4] }, memory: [] }
});
const card = (name, now, folderId = null) => createCard({ name, family: 'classic', snapshot, now, folderId });

test('the database carries a folder index for saved cards', async () => {
  const factory = memoryIndexedDB();
  const db = await openLibrary(factory);

  assert.ok(db.objectStoreNames.contains('cards'));
  assert.ok(db.transaction('cards').objectStore('cards').indexNames.contains('folder'));
});

test('cards round-trip and the newest save lists first', async () => {
  const db = await openLibrary(memoryIndexedDB());
  const first = card('First', 10);
  const second = card('Second', 20);

  await putCard(db, first);
  await putCard(db, second);

  assert.deepEqual(await getCard(db, first.id), first);
  assert.deepEqual(
    (await listCards(db)).map((entry) => entry.name),
    ['Second', 'First']
  );
});

test('a second put of the same card replaces it', async () => {
  const db = await openLibrary(memoryIndexedDB());
  const saved = card('Draft', 10);

  await putCard(db, saved);
  await putCard(db, { ...saved, name: 'Front door', updatedAt: 30 });

  const { name, updatedAt } = await getCard(db, saved.id);
  assert.equal(name, 'Front door');
  assert.equal(updatedAt, 30);
  assert.equal((await listCards(db)).length, 1);
});

test('listing a folder skips cards outside it', async () => {
  const db = await openLibrary(memoryIndexedDB());

  await putCard(db, card('Loose', 10));
  await putCard(db, card('In folder', 20, 'work'));
  await putCard(db, card('Also loose', 30));

  assert.deepEqual(
    (await listCards(db, { folderId: 'work' })).map((entry) => entry.name),
    ['In folder']
  );
  assert.equal((await listCards(db, { folderId: null })).length, 2);
  assert.equal((await listCards(db)).length, 3);
});

test('deleting removes the card and a missing id reads as null', async () => {
  const db = await openLibrary(memoryIndexedDB());
  const saved = card('Temporary', 10);

  await putCard(db, saved);
  await deleteCard(db, saved.id);

  assert.equal(await getCard(db, saved.id), null);
  assert.deepEqual(await listCards(db), []);
});

test('a browser without IndexedDB reports storage as unavailable', async () => {
  await assert.rejects(openLibrary(undefined), /storage/i);
});
