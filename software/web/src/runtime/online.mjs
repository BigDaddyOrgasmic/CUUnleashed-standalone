// Reachability for the online-only features (release catalogue and downloads).
// The shell declares INTERNET, but GrapheneOS can revoke it per app, so the UI
// asks instead of assuming: navigator.onLine is the cheap check, a probe the
// real answer.

export const REMOTE_BASE = 'https://cu.737478.xyz/';
const PROBE = 'updates/latest.json';
const TIMEOUT_MS = 4000;

/**
 * @param {{fetchImpl?: typeof fetch, onLine?: boolean, timeout?: number}} [options]
 */
export async function reachable({
  fetchImpl = globalThis.fetch,
  onLine = globalThis.navigator?.onLine,
  timeout = TIMEOUT_MS
} = {}) {
  // An offline build has no INTERNET permission; GrapheneOS can also revoke it.
  if (globalThis.ChameleonNative?.network?.() === false) {
    return false;
  }
  if (onLine === false) {
    return false;
  }
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeout);
  try {
    const response = await fetchImpl(new URL(PROBE, REMOTE_BASE), {
      cache: 'no-store',
      signal: controller.signal
    });
    return response.ok;
  } catch {
    return false;
  } finally {
    clearTimeout(timer);
  }
}

/** The catalogue base when the network answers, otherwise null. */
export async function onlineBase(options) {
  return (await reachable(options)) ? REMOTE_BASE : null;
}
