import assert from 'node:assert/strict';
import test from 'node:test';
import {
  CATALOGUE,
  KEY_LENGTHS,
  MIN_KEYS,
  parseDictionary,
  parseEntry,
  verifiedKeys
} from '../src/recovery/catalogue.mjs';
import { sha256 } from '../src/runtime/sha256.mjs';

const body = (count = MIN_KEYS) =>
  Array.from({ length: count }, (_, index) => index.toString(16).padStart(12, '0').toUpperCase()).join('\n');
const digest = async (text) => sha256(new TextEncoder().encode(text));

const entry = async (overrides = {}) => ({
  id: 'sample',
  name: 'Sample keys',
  url: 'https://raw.githubusercontent.com/example/repo/main/keys.dic',
  sha256: await digest(body()),
  keyLength: 12,
  ...overrides
});

test('every catalogue entry is complete and unique', () => {
  const ids = new Set();

  assert.ok(CATALOGUE.length > 0);
  for (const raw of CATALOGUE) {
    const entry = parseEntry(raw);
    assert.ok(!ids.has(entry.id), `duplicate id ${entry.id}`);
    ids.add(entry.id);
    assert.ok(KEY_LENGTHS.includes(entry.keyLength));
    assert.match(entry.sha256, /^[0-9a-f]{64}$/);
    assert.match(entry.url, /^https:\/\//);
  }
});

test('a good entry parses and its keys survive verification', async () => {
  const good = parseEntry(await entry());
  const text = body();

  assert.equal(good.id, 'sample');
  assert.deepEqual(await verifiedKeys(good, new TextEncoder().encode(text)), {
    keys: text.split('\n'),
    keyLength: 12
  });
});

test('an entry with a bad hash shape is refused', async () => {
  const good = await entry();

  assert.throws(() => parseEntry({ ...good, sha256: 'xyz' }), /checksum/i);
  assert.throws(() => parseEntry({ ...good, sha256: undefined }), /checksum/i);
});

test('an entry without a usable url or name is refused', async () => {
  const good = await entry();

  assert.throws(() => parseEntry({ ...good, url: 'http://example.com/keys.dic' }), /url/i);
  assert.throws(() => parseEntry({ ...good, name: '  ' }), /name/i);
  assert.throws(() => parseEntry({ ...good, keyLength: 10 }), /length/i);
});

test('a body that does not match the recorded hash is refused', async () => {
  const good = parseEntry(await entry());

  await assert.rejects(verifiedKeys(good, new TextEncoder().encode(body().replace(/^0/, '7'))), /checksum/i);
});

test('a short body is refused even with a matching hash', async () => {
  const text = body(MIN_KEYS - 1);
  const short = parseEntry(await entry({ sha256: await digest(text) }));

  await assert.rejects(verifiedKeys(short, new TextEncoder().encode(text)), /short/i);
  assert.throws(() => parseDictionary(text, 12), /short/i);
});

test('parsing keeps only the declared length, upper-cases and dedupes', () => {
  const text = [
    '# header',
    'a0a1a2a3a4a5',
    'A0A1A2A3A4A5',
    '010203040506  sector 0',
    'ffffffffffff',
    '111111111111',
    'deadbeef'
  ].join('\n');
  const result = parseDictionary(text, 12);

  assert.equal(result.keyLength, 12);
  assert.deepEqual(result.keys, ['A0A1A2A3A4A5', '010203040506', 'FFFFFFFFFFFF', '111111111111']);
});

test('a body over the import limit is refused', () => {
  const text = Array.from({ length: 9000 }, () => 'A0A1A2A3A4A5').join('\n');

  assert.throws(() => parseDictionary(text, 12), /large/i);
});
