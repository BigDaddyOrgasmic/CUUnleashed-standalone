import test from 'node:test';
import assert from 'node:assert/strict';
import { passwordScan, setPasswordScan } from '../src/runtime/lf-password.mjs';
import { setExperimental } from '../src/runtime/features.mjs';

function storage(initial = {}) {
  const map = new Map(Object.entries(initial));
  return {
    getItem: (key) => map.get(key) ?? null,
    setItem: (key, value) => map.set(key, value)
  };
}

test('the scan preference is off by default and off while the gate is off', () => {
  assert.equal(passwordScan(storage()), false);
  assert.equal(passwordScan(storage({ 'chameleon-experimental': '1' })), false);
  assert.equal(
    passwordScan(storage({ 'chameleon-experimental': '0', 'chameleon-lf-password-scan': '1' })),
    false
  );
});

test('the preference applies once the gate is on and survives storage failure', () => {
  const store = storage();
  setExperimental(true, store);
  assert.equal(setPasswordScan(true, store), true);
  assert.equal(passwordScan(store), true);
  assert.equal(setPasswordScan(false, store), false);
  assert.equal(passwordScan(store), false);
  assert.equal(
    passwordScan({
      getItem: () => {
        throw new Error('blocked');
      }
    }),
    false
  );
  const broken = {
    getItem: () => '1',
    setItem: () => {
      throw new Error('blocked');
    }
  };
  assert.equal(setPasswordScan(true, broken), true);
});
