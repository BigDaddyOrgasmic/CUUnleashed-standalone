// Library storage: one IndexedDB database per browser. Cards are keyed by id
// and indexed by folder, so folder listing stays cheap once folders arrive.

const NAME = 'chameleon-library';
const VERSION = 1;
const STORE = 'cards';
const FOLDER_INDEX = 'folder';

/** @param {IDBRequest} request */
function settle(request) {
  return new Promise((resolve, reject) => {
    request.onsuccess = () => resolve(request.result);
    request.onerror = () => reject(request.error ?? new Error('Library storage unavailable'));
  });
}

/** @param {IDBFactory} [factory] */
export function openLibrary(factory = globalThis.indexedDB) {
  if (!factory) {
    return Promise.reject(new Error('Browser storage unavailable'));
  }
  return new Promise((resolve, reject) => {
    let request;
    try {
      request = factory.open(NAME, VERSION);
    } catch (error) {
      reject(error);
      return;
    }
    request.onupgradeneeded = () => {
      const db = request.result;
      if (!db.objectStoreNames.contains(STORE)) {
        db.createObjectStore(STORE, { keyPath: 'id' }).createIndex(FOLDER_INDEX, 'folderId');
      }
    };
    request.onsuccess = () => resolve(request.result);
    request.onerror = () => reject(request.error ?? new Error('Library storage unavailable'));
  });
}

function objectStore(db, mode = 'readonly') {
  return db.transaction(STORE, mode).objectStore(STORE);
}

/**
 * @param {IDBDatabase} db
 * @param {object} card
 */
export async function putCard(db, card) {
  await settle(objectStore(db, 'readwrite').put(card));
  return card;
}

/**
 * @param {IDBDatabase} db
 * @param {string} id
 */
export async function getCard(db, id) {
  return (await settle(objectStore(db).get(id))) ?? null;
}

/**
 * @param {IDBDatabase} db
 * @param {string} id
 */
export async function deleteCard(db, id) {
  await settle(objectStore(db, 'readwrite').delete(id));
}

/**
 * Newest save first. An explicit null folder lists the cards outside every
 * folder; an omitted folder lists all of them.
 * @param {IDBDatabase} db
 * @param {{folderId?: string|null}} [options]
 */
export async function listCards(db, options = {}) {
  const store = objectStore(db);
  if (options.folderId === undefined) {
    return (await settle(store.getAll())).sort((first, second) => second.updatedAt - first.updatedAt);
  }
  if (options.folderId === null) {
    const cards = await settle(store.getAll());
    return cards
      .filter((card) => card.folderId === null)
      .sort((first, second) => second.updatedAt - first.updatedAt);
  }
  return (await settle(store.index(FOLDER_INDEX).getAll(options.folderId))).sort(
    (first, second) => second.updatedAt - first.updatedAt
  );
}
