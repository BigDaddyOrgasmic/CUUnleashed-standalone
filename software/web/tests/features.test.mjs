import test from 'node:test';
import assert from 'node:assert/strict';
import { experimental, setExperimental } from '../src/runtime/features.mjs';

function storage(initial = {}) {
  const values = new Map(Object.entries(initial));
  return {
    getItem: (key) => (values.has(key) ? values.get(key) : null),
    setItem: (key, value) => values.set(key, value),
    values
  };
}

test('the gate is off by default', () => {
  assert.equal(experimental(storage()), false);
});

test('a stored 1 turns it on, anything else is off', () => {
  assert.equal(experimental(storage({ 'chameleon-experimental': '1' })), true);
  assert.equal(experimental(storage({ 'chameleon-experimental': '0' })), false);
  assert.equal(experimental(storage({ 'chameleon-experimental': 'yes' })), false);
});

test('setting persists and reports the new value', () => {
  const store = storage();
  assert.equal(setExperimental(true, store), true);
  assert.equal(store.values.get('chameleon-experimental'), '1');
  assert.equal(experimental(store), true);
  assert.equal(setExperimental(false, store), false);
  assert.equal(store.values.get('chameleon-experimental'), '0');
});

test('storage failures fall back to off and do not throw', () => {
  const broken = {
    getItem: () => {
      throw new Error('denied');
    },
    setItem: () => {
      throw new Error('denied');
    }
  };
  assert.equal(experimental(broken), false);
  assert.equal(setExperimental(true, broken), true);
});

test('a change dispatches one window event with the new value', (t) => {
  const seen = [];
  const previous = globalThis.window;
  t.after(() => {
    globalThis.window = previous;
  });
  globalThis.window = { dispatchEvent: (event) => seen.push(event.detail) };
  setExperimental(true, storage());
  setExperimental(false, storage());
  assert.deepEqual(seen, [true, false]);
});
