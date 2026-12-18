// A saved card is one Studio snapshot the user chose to keep: its name and the
// tag family it belongs to. Records are validated on the way in and on the way
// out, so a broken card fails at save time instead of at open time.

export const CARD_VERSION = 1;
export const CARD_NAME_MAX = 80;
export const CARD_SNAPSHOT_MAX = 100000;
export const FAMILIES = ['classic', 'type2', 'desfire', 'identity', 'lf', 'nfcv', 'st25tb'];

const FAMILY_LABELS = {
  classic: 'MIFARE Classic',
  type2: 'Type 2',
  desfire: 'DESFire',
  identity: 'Identity',
  lf: 'RFID',
  nfcv: 'NFC-V',
  st25tb: 'ST25TB'
};

/** @param {string} family */
export const familyLabel = (family) => FAMILY_LABELS[family] ?? family;

/** @param {{kind?: string}} [document] */
export function cardFamily(document) {
  return document?.kind ?? 'classic';
}

/** @param {string} value */
export function validateName(value) {
  const name = String(value ?? '').trim();
  if (!name) {
    return 'Enter a name';
  }
  if (name.length > CARD_NAME_MAX) {
    return `Use ${CARD_NAME_MAX} characters or fewer`;
  }
  return null;
}

/** @param {string} snapshot */
function readSnapshot(snapshot) {
  if (typeof snapshot !== 'string' || !snapshot.length || snapshot.length > CARD_SNAPSHOT_MAX) {
    throw new Error('Invalid card snapshot');
  }
  let parsed;
  try {
    parsed = JSON.parse(snapshot);
  } catch {
    throw new Error('Invalid card snapshot');
  }
  if (parsed?.version !== 1 || !parsed.document) {
    throw new Error('Invalid card snapshot');
  }
  return parsed.document;
}

function record({ id, version, name, family, snapshot, folderId, createdAt, updatedAt }) {
  if (version !== CARD_VERSION) {
    throw new Error(`Card version ${version} is not ${CARD_VERSION}`);
  }
  if (!FAMILIES.includes(family)) {
    throw new Error(`Unknown card family “${family}”`);
  }
  const problem = validateName(name);
  if (problem) {
    throw new Error(`Invalid card name: ${problem}`);
  }
  if (cardFamily(readSnapshot(snapshot)) !== family) {
    throw new Error('Card family does not match its snapshot');
  }
  return {
    id: String(id),
    version: CARD_VERSION,
    name: String(name).trim(),
    family,
    snapshot,
    folderId: folderId ?? null,
    createdAt: Number(createdAt),
    updatedAt: Number(updatedAt)
  };
}

/**
 * @param {{name: string, family: string, snapshot: string, folderId?: string|null, now?: number, id?: string}} input
 */
export function createCard({
  name,
  family,
  snapshot,
  folderId = null,
  now = Date.now(),
  id = crypto.randomUUID()
}) {
  return record({
    id,
    version: CARD_VERSION,
    name,
    family,
    snapshot,
    folderId,
    createdAt: now,
    updatedAt: now
  });
}

/** @param {string} text */
export function parseCard(text) {
  let saved;
  try {
    saved = JSON.parse(text);
  } catch {
    throw new Error('Invalid saved card');
  }
  if (!saved || typeof saved !== 'object' || Array.isArray(saved)) {
    throw new Error('Invalid saved card');
  }
  return record(saved);
}

/** @param {object} card */
export function serializeCard(card) {
  return JSON.stringify(record(card));
}
