import { fetchEntry } from './catalogue.mjs';

export const NAMED_KEY = 'chameleon-dictionary-v2';
export const MAX_STORED_KEYS = 20000;
const KEY_LENGTHS = [8, 12, 32];
const storedKey = (key) =>
  typeof key === 'string' && KEY_LENGTHS.includes(key.length) && /^[0-9A-F]+$/.test(key);

/**
 * Stored named dictionaries, newest last. Unreadable rows are dropped so one
 * bad write cannot block the list.
 * @param {{getItem: Function}} storage
 */
export function storedDictionaries(storage) {
  let saved;
  try {
    saved = JSON.parse(storage.getItem(NAMED_KEY) || '[]');
  } catch {
    return [];
  }
  if (!Array.isArray(saved)) {
    return [];
  }
  return saved
    .filter(
      (entry) =>
        entry &&
        typeof entry.id === 'string' &&
        typeof entry.name === 'string' &&
        Array.isArray(entry.keys) &&
        entry.keys.some(storedKey)
    )
    .map((entry) => ({
      id: entry.id,
      name: entry.name,
      keys: entry.keys.filter(storedKey),
      addedAt: Number(entry.addedAt) || 0
    }));
}

/**
 * Stores a downloaded dictionary with every key deduplicated against all
 * stored entries. `full` means the key limit stopped the write short.
 * @param {{getItem: Function, setItem: Function}} storage
 * @param {{id: string, name: string, keys: string[], now?: number}} input
 */
export function storeDictionary(storage, { id, name, keys, now = Date.now() }) {
  const entries = storedDictionaries(storage);
  const known = new Set(entries.flatMap((entry) => entry.keys));
  const wanted = [...new Set(keys)].filter((key) => storedKey(key) && !known.has(key));
  const fresh = wanted.slice(0, Math.max(0, MAX_STORED_KEYS - known.size));
  const existing = entries.find((entry) => entry.id === id);
  if (existing) {
    existing.keys = [...existing.keys, ...fresh];
    existing.addedAt = now;
  } else {
    entries.push({ id, name, keys: fresh, addedAt: now });
  }
  storage.setItem(NAMED_KEY, JSON.stringify(entries));
  return { added: fresh.length, full: fresh.length < wanted.length };
}

/**
 * Appends keys to a dictionary text, keeping comments and existing keys.
 * @param {string} text
 * @param {string[]} keys
 */
export function mergeKeys(text, keys) {
  const known = new Set(
    text
      .split(/\r?\n/)
      .map((line) => line.trim().toUpperCase())
      .filter(Boolean)
  );
  const fresh = [...new Set(keys)].filter((key) => !known.has(key));
  if (!fresh.length) {
    return text;
  }
  const base = text.replace(/\s+$/, '');
  return base ? `${base}\n${fresh.join('\n')}` : fresh.join('\n');
}

/**
 * Downloads, verifies and stores one catalogue entry. Returns the key count
 * added to the personal dictionary.
 * @param {object} entry parsed catalogue entry
 * @param {{storage: object, fetcher?: Function, signal?: AbortSignal, now?: number}} options
 */
export async function downloadDictionary(entry, { storage, fetcher, signal, now = Date.now() }) {
  const { keys } = await fetchEntry(entry, fetcher, signal);
  const { added, full } = storeDictionary(storage, { id: entry.id, name: entry.name, keys, now });
  if (full) {
    throw new Error(`Kept ${added} keys; the ${MAX_STORED_KEYS}-key limit is reached`);
  }
  return added;
}

export async function filterDictionary({ call, uid, keys, collect, observations: prefix = [] }) {
  const observations = [...prefix];
  const plan = await call({ op: 'recovery_plan', static_nonce: false, prefix_count: 0 });
  let count = Math.max(1, plan.dictionary_start_count - observations.length);

  for (;;) {
    observations.push(...(await collect(count)));
    const result = await call({
      op: 'filter_dictionary',
      uid,
      keys,
      observations,
      weak_prng: false,
      adaptive: true
    });
    if (!result.next_count) {
      return result;
    }
    count = result.next_count;
  }
}
