// Whether a scan may try the factory passwords on a locked tag. Only
// meaningful while the experimental gate is on, since the switch lives there.
// Storage failures degrade to off, like the gate itself.

import { experimental } from './features.mjs';

const KEY = 'chameleon-lf-password-scan';

/** @param {{getItem: Function}} [storage] */
export function passwordScan(storage = globalThis.localStorage) {
  try {
    return experimental(storage) && storage.getItem(KEY) === '1';
  } catch {
    return false;
  }
}

/**
 * @param {boolean} on
 * @param {{getItem: Function, setItem: Function}} [storage]
 */
export function setPasswordScan(on, storage = globalThis.localStorage) {
  try {
    storage.setItem(KEY, on ? '1' : '0');
  } catch {
    // Storage is unavailable; the caller still applies the returned state.
  }
  return passwordScan(storage);
}
