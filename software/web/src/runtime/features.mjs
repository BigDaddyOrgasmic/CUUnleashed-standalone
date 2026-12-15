// App-local feature gate. Off by default so a fresh install stays stock; the
// Device page switch turns it on. Storage failures degrade to off.

const KEY = 'chameleon-experimental';
export const FEATURES_EVENT = 'chameleon-features';

/** @param {{getItem: Function}} [storage] */
export function experimental(storage = globalThis.localStorage) {
  try {
    return storage.getItem(KEY) === '1';
  } catch {
    return false;
  }
}

/**
 * @param {boolean} on
 * @param {{setItem: Function}} [storage]
 */
export function setExperimental(on, storage = globalThis.localStorage) {
  const value = on ? '1' : '0';
  try {
    storage.setItem(KEY, value);
  } catch {
    // Storage is unavailable; the event and in-page state still apply.
  }
  globalThis.window?.dispatchEvent(new CustomEvent(FEATURES_EVENT, { detail: on }));
  return on;
}

/** @param {(on: boolean) => void} callback */
export function onFeaturesChange(callback) {
  globalThis.window?.addEventListener(FEATURES_EVENT, (event) => callback(event.detail));
}
