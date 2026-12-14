import test from 'node:test';
import assert from 'node:assert/strict';
import { onlineBase, reachable, REMOTE_BASE } from '../src/runtime/online.mjs';

const ok = { ok: true };

test('an offline build or a revoked permission skips the probe', async (t) => {
  let calls = 0;
  t.after(() => {
    delete globalThis.ChameleonNative;
  });
  for (const allowed of [false]) {
    globalThis.ChameleonNative = { network: () => allowed };
    const value = await reachable({
      onLine: true,
      fetchImpl: async () => {
        calls++;
        return ok;
      }
    });
    assert.equal(value, false);
  }
  assert.equal(calls, 0);
});

test('a known offline navigator skips the probe', async () => {
  let calls = 0;
  const value = await reachable({
    onLine: false,
    fetchImpl: async () => {
      calls++;
      return ok;
    }
  });
  assert.equal(value, false);
  assert.equal(calls, 0);
});

test('a successful probe reports reachable', async () => {
  const urls = [];
  const value = await reachable({
    onLine: true,
    fetchImpl: async (url) => {
      urls.push(url.href);
      return ok;
    }
  });
  assert.equal(value, true);
  assert.deepEqual(urls, [REMOTE_BASE + 'updates/latest.json']);
});

test('a failed fetch or non-200 reports unreachable', async () => {
  for (const fetchImpl of [
    async () => {
      throw new TypeError('Failed to fetch');
    },
    async () => ({ ok: false })
  ]) {
    assert.equal(await reachable({ onLine: true, fetchImpl }), false);
  }
});

test('a probe that outlives the timeout reports unreachable', async () => {
  const started = Date.now();
  const value = await reachable({
    onLine: true,
    timeout: 20,
    fetchImpl: (url, { signal }) =>
      new Promise((resolve, reject) => {
        signal.addEventListener('abort', () => reject(signal.reason));
      })
  });
  assert.equal(value, false);
  assert.ok(Date.now() - started >= 15);
});

test('the base is the remote origin only while reachable', async () => {
  assert.equal(await onlineBase({ onLine: true, fetchImpl: async () => ok }), REMOTE_BASE);
  assert.equal(await onlineBase({ onLine: false }), null);
});
