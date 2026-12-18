import test from 'node:test';
import { sha256 } from '../src/runtime/sha256.mjs';
import assert from 'node:assert/strict';
import {
  MAX_STORED_KEYS,
  filterDictionary,
  NAMED_KEY,
  downloadDictionary,
  mergeKeys,
  storeDictionary,
  storedDictionaries
} from '../src/recovery/dictionary.mjs';

test('dictionary filtering collects additional evidence before returning candidates', async () => {
  const keys = [Array(6).fill(255)];
  const result = { next_count: 0, candidates: keys, exhausted: true };
  const batches = [];
  const observations = [];
  const filtered = await filterDictionary({
    uid: [1, 2, 3, 4],
    keys,
    collect: async (count) => {
      batches.push(count);
      return Array.from({ length: count }, () => ({ nt1: batches.length }));
    },
    call: async (request) => {
      if (request.op === 'recovery_plan') {
        return { dictionary_start_count: 3 };
      }
      assert.equal(request.op, 'filter_dictionary');
      assert.deepEqual(request.keys, keys);
      observations.push(structuredClone(request.observations));
      return observations.length === 1 ? { next_count: 1, candidates: [] } : result;
    }
  });
  assert.equal(filtered, result);
  assert.deepEqual(batches, [3, 1]);
  assert.deepEqual(
    observations.map((records) => records.length),
    [3, 4]
  );
  assert.deepEqual(observations[1].slice(0, 3), observations[0]);
});

test('dictionary filtering stops when capture fails instead of using incomplete evidence', async () => {
  const failure = new Error('Operation cancelled');
  await assert.rejects(
    filterDictionary({
      uid: [1, 2, 3, 4],
      keys: [],
      collect: async () => {
        throw failure;
      },
      call: async (request) => {
        assert.equal(request.op, 'recovery_plan');
        return { dictionary_start_count: 3 };
      }
    }),
    (error) => error === failure
  );
});

test('dictionary filtering reuses a sweep prefix and still collects fresh evidence', async () => {
  const prefix = [{ nt1: 1 }, { nt1: 2 }];
  const batches = [];
  await filterDictionary({
    uid: [1, 2, 3, 4],
    keys: [],
    observations: prefix,
    collect: async (count) => {
      batches.push(count);
      return [{ nt1: 3 }];
    },
    call: async (request) => {
      if (request.op === 'recovery_plan') {
        return { dictionary_start_count: 3 };
      }
      assert.deepEqual(request.observations, [...prefix, { nt1: 3 }]);
      return { next_count: 0, candidates: [], exhausted: true };
    }
  });
  assert.deepEqual(batches, [1]);
  assert.equal(prefix.length, 2, 'the caller retains its original evidence');
});

const storage = () => {
  const data = new Map();
  return {
    getItem: (key) => (data.has(key) ? data.get(key) : null),
    setItem: (key, value) => data.set(key, String(value)),
    raw: data
  };
};
const keysOf = (count, prefix = '') =>
  Array.from({ length: count }, (_, index) => (prefix + index.toString(16)).padStart(12, '0').toUpperCase());

test('a downloaded dictionary persists deduped keys under the v2 key', async () => {
  const store = storage();
  const keys = [...keysOf(4), ...keysOf(4)];

  const result = storeDictionary(store, { id: 'sample', name: 'Sample keys', keys, now: 5 });

  assert.equal(result.added, 4);
  assert.equal(store.raw.has(NAMED_KEY), true);
  const [entry] = storedDictionaries(store);
  assert.equal(entry.name, 'Sample keys');
  assert.deepEqual(entry.keys, keysOf(4));
});

test('a repeated download adds nothing and keeps one entry', async () => {
  const store = storage();
  const keys = keysOf(6);

  await storeDictionary(store, { id: 'sample', name: 'Sample keys', keys });
  const again = await storeDictionary(store, { id: 'sample', name: 'Sample keys', keys });

  assert.equal(again.added, 0);
  assert.equal(storedDictionaries(store).length, 1);
  assert.equal(storedDictionaries(store)[0].keys.length, 6);
});

test('keys already known from another source are skipped', async () => {
  const store = storage();

  await storeDictionary(store, { id: 'first', name: 'First', keys: keysOf(4) });
  const second = await storeDictionary(store, {
    id: 'second',
    name: 'Second',
    keys: ['000000000001', 'ABCABCABCABC']
  });

  assert.equal(second.added, 1);
  assert.deepEqual(storedDictionaries(store)[1].keys, ['ABCABCABCABC']);
});

test('the store stops at the key limit instead of growing without bound', async () => {
  const store = storage();
  await storeDictionary(store, { id: 'first', name: 'First', keys: keysOf(MAX_STORED_KEYS) });

  const extra = await storeDictionary(store, { id: 'second', name: 'Second', keys: ['ABCABCABCABC'] });

  assert.equal(extra.added, 0);
  assert.equal(extra.full, true);
});

test('unreadable stored dictionaries are ignored', () => {
  const store = storage();
  store.setItem(NAMED_KEY, 'not json');
  assert.deepEqual(storedDictionaries(store), []);

  store.setItem(
    NAMED_KEY,
    JSON.stringify([
      { id: 'x', name: 'X', keys: ['zzz'] },
      { id: 'y', name: 'Y', keys: ['A0A1A2A3A4A5'] }
    ])
  );
  assert.deepEqual(storedDictionaries(store), [{ id: 'y', name: 'Y', keys: ['A0A1A2A3A4A5'], addedAt: 0 }]);
});

test('merging into the personal dictionary keeps comments and skips duplicates', () => {
  const text = '# mine\na0a1a2a3a4a5\n';
  const merged = mergeKeys(text, ['A0A1A2A3A4A5', 'FFFFFFFFFFFF']);

  assert.equal(merged, '# mine\na0a1a2a3a4a5\nFFFFFFFFFFFF');
  assert.equal(mergeKeys(merged, ['FFFFFFFFFFFF']), merged);
  assert.equal(mergeKeys('', ['FFFFFFFFFFFF']), 'FFFFFFFFFFFF');
});

test('a download verifies the body before it stores anything', async () => {
  const store = storage();
  const body = new TextEncoder().encode(keysOf(4).join('\n'));
  const digest = await sha256(body);
  const entry = {
    id: 'sample',
    name: 'Sample',
    url: 'https://example.test/keys.dic',
    sha256: digest,
    keyLength: 12
  };

  const added = await downloadDictionary(entry, { storage: store, fetcher: async () => body });
  assert.equal(added, 4);
  assert.deepEqual(storedDictionaries(store)[0].keys, keysOf(4));

  const broken = { ...entry, sha256: 'f'.repeat(64) };
  await assert.rejects(
    downloadDictionary(broken, { storage: store, fetcher: async () => body }),
    /checksum/i
  );
});
