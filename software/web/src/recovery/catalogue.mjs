import { sha256 } from '../runtime/sha256.mjs';

// Curated key sources. Entries are pinned by SHA-256 and a key floor so a
// moved or truncated file fails closed instead of filling the recovery
// dictionary with junk. Texts are the upstream default-key lists, Comment and
// blank handling is the source's own.
export const MIN_KEYS = 4;
export const MAX_BYTES = 100000;
export const KEY_LENGTHS = [12, 8, 32];
const ID = /^[a-z0-9-]{3,40}$/;
const NAME_MAX = 60;

const PROXMARK =
  'https://raw.githubusercontent.com/RfidResearchGroup/proxmark3/refs/heads/master/client/dictionaries/';

export const CATALOGUE = [
  {
    id: 'proxmark3-mfc',
    name: 'Proxmark3 · MIFARE Classic',
    url: PROXMARK + 'mfc_default_keys.dic',
    sha256: '9e32e7ac46e7cd278a3a5e291d1adea5a4367da6b55352eecc8bea5e62679066',
    keyLength: 12
  },
  {
    id: 'flipper-mfc',
    name: 'Flipper Zero · MIFARE Classic',
    url: 'https://raw.githubusercontent.com/DarkFlippers/unleashed-firmware/refs/heads/dev/applications/main/nfc/resources/nfc/assets/mf_classic_dict.nfc',
    sha256: 'f540bf7ae9c359f46eb93e257587554a54e80f5a9961693a9a645c2401d9c64a',
    keyLength: 12
  },
  {
    id: 'proxmark3-t55xx',
    name: 'Proxmark3 · T55XX passwords',
    url: PROXMARK + 't55xx_default_pwds.dic',
    sha256: '23c68d6767a5eec59b36045d3cbd5a97a2cf42724f6e8c4ce38e0522be7945fd',
    keyLength: 8
  },
  {
    id: 'proxmark3-mfulc',
    name: 'Proxmark3 · MIFARE Ultralight C',
    url: PROXMARK + 'mfulc_default_keys.dic',
    sha256: '8575d0407d520c1b7b62dcfb63dbe0d928e5322a4ebf021433c7f96a81cf48fb',
    keyLength: 32
  },
  {
    id: 'proxmark3-mfp',
    name: 'Proxmark3 · MIFARE Plus',
    url: PROXMARK + 'mfp_default_keys.dic',
    sha256: '95b50cbcdfddb91fb431280b086af31751f0d373e7ae0d24a39d2adcf4bdfabf',
    keyLength: 32
  }
];

/** @param {object} raw */
export function parseEntry(raw) {
  const id = String(raw?.id ?? '');
  if (!ID.test(id)) {
    throw new Error(`Invalid catalogue id “${id}”`);
  }
  const name = String(raw?.name ?? '').trim();
  if (!name || name.length > NAME_MAX) {
    throw new Error(`Invalid catalogue name for ${id}`);
  }
  const url = String(raw?.url ?? '');
  if (!url.startsWith('https://')) {
    throw new Error(`Invalid catalogue url for ${id}`);
  }
  const sha256 = String(raw?.sha256 ?? '').toLowerCase();
  if (!/^[0-9a-f]{64}$/.test(sha256)) {
    throw new Error(`Invalid catalogue checksum for ${id}`);
  }
  const keyLength = Number(raw?.keyLength);
  if (!KEY_LENGTHS.includes(keyLength)) {
    throw new Error(`Invalid key length for ${id}`);
  }
  return { id, name, url, sha256, keyLength };
}

/**
 * One key per line, `#` comments, the first token wins. Only the declared
 * length is kept, so a mixed list cannot smuggle foreign keys in.
 * @param {string} text
 * @param {number} keyLength
 */
export function parseDictionary(text, keyLength) {
  if (typeof text !== 'string' || !text) {
    throw new Error('Dictionary is empty');
  }
  const bytes = new TextEncoder().encode(text).length;
  if (bytes > MAX_BYTES) {
    throw new Error(`Dictionary is too large (over ${MAX_BYTES} bytes)`);
  }

  const pattern = new RegExp(`^[0-9a-f]{${keyLength}}$`, 'i');
  const keys = new Set();
  for (const line of text.split(/\r?\n/)) {
    const key = line.trim().replace(/#/g, ' ').split(' ')[0];
    if (pattern.test(key)) {
      keys.add(key.toUpperCase());
    }
  }

  if (keys.size < MIN_KEYS) {
    throw new Error(`Dictionary is too short (${keys.size} of ${MIN_KEYS} keys)`);
  }
  return { keys: [...keys], keyLength };
}

/** @param {Uint8Array} bytes */
async function digest(bytes) {
  return sha256(bytes);
}

/**
 * @param {object} entry parsed entry
 * @param {Uint8Array} bytes downloaded body
 */
export async function verifiedKeys(entry, bytes) {
  if ((await digest(bytes)) !== entry.sha256) {
    throw new Error('Dictionary checksum mismatch');
  }
  return parseDictionary(new TextDecoder().decode(bytes), entry.keyLength);
}

/**
 * Fetches and verifies one entry. The fetcher may return a Response or the
 * body bytes directly.
 * @param {object} entry parsed entry
 * @param {Function} [fetcher]
 * @param {AbortSignal} [signal]
 */
export async function fetchEntry(entry, fetcher = globalThis.fetch, signal) {
  if (!fetcher) {
    throw new Error('Downloading needs a network');
  }
  const response = await fetcher(entry.url, { signal });
  let bytes;
  if (response instanceof Uint8Array) {
    bytes = response;
  } else if (response?.arrayBuffer) {
    if (response.ok === false) {
      throw new Error(`Download failed (${response.status})`);
    }
    bytes = new Uint8Array(await response.arrayBuffer());
  } else {
    throw new Error('Download failed');
  }
  if (bytes.length > MAX_BYTES) {
    throw new Error(`Dictionary is too large (over ${MAX_BYTES} bytes)`);
  }
  return verifiedKeys(entry, bytes);
}
