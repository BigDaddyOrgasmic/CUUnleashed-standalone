import test from 'node:test';
import assert from 'node:assert/strict';
import { featureGateView } from '../src/ui/feature-gate.mjs';

function storage(initial = {}) {
  const values = new Map(Object.entries(initial));
  return {
    getItem: (key) => (values.has(key) ? values.get(key) : null),
    setItem: (key, value) => values.set(key, value),
    values
  };
}

function elements() {
  const attributes = {};
  const toggle = {
    disabled: false,
    onclick: null,
    setAttribute: (name, value) => {
      attributes[name] = value;
    },
    getAttribute: (name) => attributes[name]
  };
  return { toggle, hint: { textContent: '' }, card: { hidden: true }, attributes };
}

test('the view paints the stored value', () => {
  const { toggle, hint, card, attributes } = elements();
  featureGateView({ storage: storage({ 'chameleon-experimental': '1' }), toggle, hint, card });
  assert.equal(attributes['aria-checked'], 'true');
  assert.equal(card.hidden, false);
  assert.match(hint.textContent, /on/i);
});

test('off by default and the card still shows the switch', () => {
  const { toggle, hint, card, attributes } = elements();
  featureGateView({ storage: storage(), toggle, hint, card });
  assert.equal(attributes['aria-checked'], 'false');
  assert.equal(card.hidden, false);
  assert.match(hint.textContent, /off/i);
});

test('clicking flips the flag and the label', () => {
  const store = storage();
  const { toggle, hint, attributes } = elements();
  featureGateView({ storage: store, toggle, hint, card: { hidden: true } });
  toggle.onclick();
  assert.equal(store.values.get('chameleon-experimental'), '1');
  assert.equal(attributes['aria-checked'], 'true');
  toggle.onclick();
  assert.equal(store.values.get('chameleon-experimental'), '0');
  assert.equal(attributes['aria-checked'], 'false');
});

test('a consumer sees the flag change', async () => {
  const seen = [];
  const previous = globalThis.window;
  globalThis.window = {
    dispatchEvent: (event) => globalThis.window.listener?.(event),
    addEventListener: (name, fn) => {
      globalThis.window.listener = fn;
    }
  };
  try {
    const { toggle } = elements();
    featureGateView({ storage: storage(), toggle, hint: { textContent: '' }, card: { hidden: true } });
    const { onFeaturesChange } = await import('../src/runtime/features.mjs');
    onFeaturesChange((on) => seen.push(on));
    toggle.onclick();
    assert.deepEqual(seen, [true]);
  } finally {
    globalThis.window = previous;
  }
});
