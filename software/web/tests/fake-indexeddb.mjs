// A minimal in-memory IndexedDB subset for the library store: requests settle
// on a microtask, upgrades fire once per version, and indexes filter by their
// key path. Only the surface the store uses is implemented.

const clone = (value) => (value === undefined ? value : structuredClone(value));

function newRequest() {
  return { result: undefined, error: null, onsuccess: null, onerror: null, onupgradeneeded: null };
}

function succeed(request, result) {
  queueMicrotask(() => {
    request.result = result;
    request.onsuccess?.({ target: request });
  });
}

function fail(request, error) {
  queueMicrotask(() => {
    request.error = error;
    request.onerror?.({ target: request });
  });
}

function storeApi(store) {
  return {
    keyPath: store.keyPath,
    indexNames: { contains: (name) => store.indexes.has(name) },
    createIndex(name, path) {
      if (store.indexes.has(name)) {
        throw new Error(`ConstraintError: ${name} exists`);
      }
      store.indexes.set(name, path);
      return { name, keyPath: path };
    },
    put(value) {
      const request = newRequest();
      const key = value?.[store.keyPath];
      if (key === undefined) {
        fail(request, new Error('DataError: missing key'));
        return request;
      }
      store.rows.set(key, clone(value));
      succeed(request, key);
      return request;
    },
    get(key) {
      const request = newRequest();
      succeed(request, clone(store.rows.get(key)));
      return request;
    },
    getAll() {
      const request = newRequest();
      succeed(request, [...store.rows.values()].map(clone));
      return request;
    },
    delete(key) {
      const request = newRequest();
      store.rows.delete(key);
      succeed(request, undefined);
      return request;
    },
    index(name) {
      const path = store.indexes.get(name);
      if (path === undefined) {
        throw new Error(`NotFoundError: ${name}`);
      }
      return {
        name,
        getAll(value) {
          const request = newRequest();
          succeed(request, [...store.rows.values()].filter((row) => row[path] === value).map(clone));
          return request;
        }
      };
    }
  };
}

function database(record) {
  return {
    version: record.version,
    objectStoreNames: { contains: (name) => record.stores.has(name) },
    createObjectStore(name, options = {}) {
      if (record.stores.has(name)) {
        throw new Error(`ConstraintError: ${name} exists`);
      }
      const store = { keyPath: options.keyPath, rows: new Map(), indexes: new Map() };
      record.stores.set(name, store);
      return storeApi(store);
    },
    transaction(name) {
      const store = record.stores.get(name);
      if (!store) {
        throw new Error(`NotFoundError: ${name}`);
      }
      return { objectStore: (requested) => storeApi(record.stores.get(requested) ?? store) };
    },
    close() {
      record.closed = true;
    }
  };
}

/** @param {Map<string, {version: number, stores: Map, closed: boolean}>} [databases] */
export function memoryIndexedDB(databases = new Map()) {
  return {
    databases,
    open(name, version = 1) {
      const request = newRequest();
      queueMicrotask(() => {
        let record = databases.get(name);
        if (record && record.version > version) {
          fail(request, new Error('VersionError'));
          return;
        }
        const fresh = !record;
        if (fresh) {
          record = { version, stores: new Map(), closed: false };
          databases.set(name, record);
        }
        const upgrade = fresh || record.version < version;
        record.version = Math.max(record.version, version);
        request.result = database(record);
        if (upgrade) {
          request.onupgradeneeded?.({ target: request, oldVersion: fresh ? 0 : record.version - 1 });
        }
        succeed(request, request.result);
      });
      return request;
    }
  };
}
