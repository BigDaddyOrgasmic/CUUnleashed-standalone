import assert from 'node:assert/strict';
import test from 'node:test';
import {
  CARD_NAME_MAX,
  CARD_VERSION,
  createCard,
  parseCard,
  serializeCard,
  validateName
} from '../src/library/model.mjs';

const snapshot = (kind = 'classic') =>
  JSON.stringify({
    version: 1,
    document: { kind, name: 'Blue fob', card: { uid: [1, 2, 3, 4] }, memory: [] }
  });

test('a card snapshot round-trips through the record', () => {
  const card = createCard({ name: '  Blue fob ', family: 'classic', snapshot: snapshot(), now: 5 });

  assert.equal(card.version, CARD_VERSION);
  assert.equal(card.name, 'Blue fob');
  assert.equal(card.folderId, null);
  assert.equal(card.createdAt, 5);
  assert.equal(parseCard(serializeCard(card)).snapshot, card.snapshot);
  assert.deepEqual(parseCard(serializeCard(card)), card);
});

test('a blank name is refused with a field message', () => {
  assert.match(validateName('   '), /name/i);
  assert.equal(validateName('Front door'), null);
  assert.throws(() => createCard({ name: '  ', family: 'classic', snapshot: snapshot() }), /name/i);
});

test('a name over the limit is refused', () => {
  assert.equal(validateName('x'.repeat(CARD_NAME_MAX)), null);
  assert.throws(
    () => createCard({ name: 'x'.repeat(CARD_NAME_MAX + 1), family: 'classic', snapshot: snapshot() }),
    new RegExp(String(CARD_NAME_MAX))
  );
});

test('an unknown family is refused', () => {
  assert.throws(() => createCard({ name: 'Fob', family: 'mifare', snapshot: snapshot() }), /family/i);
});

test('a snapshot from another family is refused', () => {
  assert.throws(() => createCard({ name: 'Fob', family: 'classic', snapshot: snapshot('type2') }), /family/i);
});

test('a record from a newer version is refused', () => {
  const card = createCard({ name: 'Fob', family: 'classic', snapshot: snapshot() });

  assert.throws(() => parseCard(JSON.stringify({ ...card, version: 2 })), /version 2/);
  assert.throws(() => parseCard('not json'), /invalid/i);
  assert.throws(() => parseCard('null'), /invalid/i);
});
